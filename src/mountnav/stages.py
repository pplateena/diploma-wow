"""Project stages: named, self-contained generations of labels, models and
detection caches (2026-08-23).

The project has crossed a line. Everything up to now was a theory probe -
single-class labels grown incrementally, detectors retrained on top of
whatever labels existed at the time, policies trained on whatever those
detectors produced. It worked as an MVP and produced real findings, but the
artifacts are entangled: `dino_mlp_full.pt` means "the head as of
2026-08-21", and nothing in the filename says which label set that was.

A **stage** freezes one generation. `data/labels/<stage>/`,
`data/models/<stage>/` and `data/policy_cache/<stage>/` hold the labels,
the detectors/policies trained from them, and the cached detector outputs
those detectors produced. Nothing crosses stage boundaries implicitly -
there is deliberately **no fallback** from one stage to another, because a
silent fallback is exactly how "which labels was this trained on" became
unanswerable in the first place. Switching stage in the UI, or passing
`--stage`, switches all three together.

Stages are declared in `data/stages.json` so the UI can list them with
human-readable titles; each stage directory also carries a README.md with
what is known about its contents.

Paths are plain relative paths (`data/...`), matching the existing
convention in `mountnav.viewer.episodes` - every tool here is run from the
repo root, and the label records store `episode` as a relative string, so
anchoring these to the repo root would silently orphan them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DATA_ROOT = Path("data")
STAGES_FILE = DATA_ROOT / "stages.json"

#: Last-resort stage name, used ONLY when `data/stages.json` cannot answer:
#: the file is missing (a fresh checkout with no `data/`), unreadable, or its
#: `active` names a stage that is not declared. It is deliberately NOT
#: "the default stage" - `default_stage()` below is, and it reads the file.
#:
#: This constant used to BE the default, frozen at `"mvp"`, with a comment
#: claiming it pointed at "the newest stage that actually has trained
#: artifacts". It stopped being true generations ago: `stages.json` declares
#: `hybrid` active and `mvp` archived, while every `... or DEFAULT_STAGE`
#: call site kept reaching into the archived stage. On 2026-08-27 that sent a
#: freshly trained gen5 policy looking for its detection set under
#: `data/detections/mvp/<variant>/meta.json`, which does not exist - the set
#: is in the hybrid tree - and blocked a flight. One source of truth now:
#: `data/stages.json`.
FALLBACK_STAGE = "mvp"

KINDS = ("labels", "models", "policy_cache")


@dataclass(frozen=True)
class Stage:
    name: str
    title: str
    description: str
    status: str        # "archived" (frozen history) | "active" (being built)
    #: Episodes held out of this stage's *detection* training. Declared here
    #: rather than hardcoded in each training script (which is how the two
    #: MVP scripts drifted from each other's notion of a holdout), and
    #: excluded from label sampling too - labelling a holdout episode
    #: defeats the point of holding it out.
    holdout: tuple[str, ...] = ()

    @property
    def labels_dir(self) -> Path:
        return DATA_ROOT / "labels" / self.name

    @property
    def models_dir(self) -> Path:
        return DATA_ROOT / "models" / self.name

    @property
    def cache_dir(self) -> Path:
        return DATA_ROOT / "policy_cache" / self.name


def load_stages(path: Path | None = None) -> list[Stage]:
    """Declared stages, in declaration order. Missing or malformed file ->
    just the fallback stage, so a fresh checkout without `data/` still
    imports.

    `path` defaults to `STAGES_FILE` *at call time*, not at definition time:
    a default argument binds once when the module is imported, so a test (or
    a tool) that repoints `stages.STAGES_FILE` would otherwise still read
    the real `data/stages.json` - which is how a test once rewrote the
    user's own active stage.
    """
    path = Path(path) if path is not None else STAGES_FILE
    try:
        doc = json.loads(path.read_text())
        return [Stage(name=s["name"], title=s.get("title", s["name"]),
                      description=s.get("description", ""),
                      status=s.get("status", "active"),
                      holdout=tuple(s.get("holdout", ())))
                for s in doc["stages"]]
    except (OSError, ValueError, KeyError, TypeError):
        # Unreadable, not JSON, or missing `stages` - all the same answer.
        # A stage list is navigation, not data: refusing to import because
        # the file is malformed would take every tool down with it.
        return [Stage(FALLBACK_STAGE, FALLBACK_STAGE, "", "active", ())]


def stage_names(path: Path | None = None) -> list[str]:
    return [s.name for s in load_stages(path)]


def active_stage(path: Path | None = None) -> str:
    """The stage the UI should open on - the last one selected there.

    Persisted in `data/stages.json` rather than a separate settings file:
    it is a property *of the stage set*, and a labelling session that
    reopens on the wrong stage is exactly how the 11 stray labels of
    2026-08-23 landed in the archived `mvp` set."""
    path = Path(path) if path is not None else STAGES_FILE
    try:
        name = json.loads(path.read_text()).get("active", FALLBACK_STAGE)
    except (OSError, ValueError, AttributeError):
        return FALLBACK_STAGE
    return name if name in stage_names(path) else FALLBACK_STAGE


def default_stage(path: Path | None = None) -> str:
    """The stage to use when a caller names none: whatever `stages.json`
    declares active.

    Deliberately a FUNCTION, and every stage-taking signature below defaults
    to `None` rather than to this call's result. A module constant - or a
    `stage: str = default_stage()` default argument - binds once at import,
    so the answer would depend on whether `stages.json` was written before
    or after this module first got imported, and would go stale the moment
    the UI calls `set_active_stage`. Resolving per call is cheap (one small
    JSON read) and cannot disagree with the file.
    """
    return active_stage(path)


def set_active_stage(name: str, path: Path | None = None) -> None:
    """Remember `name` as the stage to reopen on. Validates first, so a
    typo can never leave the file pointing at a stage that isn't declared."""
    path = Path(path) if path is not None else STAGES_FILE
    get_stage(name, path)
    doc = json.loads(path.read_text())
    doc["active"] = name
    path.write_text(json.dumps(doc, indent=2) + "\n")


def get_stage(name: str, path: Path | None = None) -> Stage:
    for stage in load_stages(path):
        if stage.name == name:
            return stage
    raise ValueError(f"unknown stage {name!r}; declared: {stage_names(path)}")


def stage_dir(kind: str, stage: str | None = None) -> Path:
    """`data/<kind>/<stage>/`. `kind` is one of KINDS.

    `stage=None` means "the active stage", resolved now - see
    `default_stage()` for why this is a sentinel and not a bound default."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; expected one of {KINDS}")
    return DATA_ROOT / kind / (stage or default_stage())


def labels_path(stage: str | None = None, name: str = "ring_bboxes.json") -> Path:
    return stage_dir("labels", stage) / name


def kind_of(name: str) -> str | None:
    """The checkpoint kind implied by a filename, or None if unrecognised."""
    return next((kind for prefix, kind in _PREFIX_KIND if name.startswith(prefix)), None)


def model_path(name: str, stage: str | None = None) -> Path:
    """Path to a named checkpoint *within* `stage`, routed to the
    subdirectory for its kind.

    A file still sitting at the old flat location wins, so a stage that has
    not been migrated keeps working. Deliberately does not fall back to
    another *stage* when missing - see the module docstring.

    When the prefix says nothing, the file is looked for WHERE IT ACTUALLY
    IS, one level down in each kind directory. `_PREFIX_KIND` only knew
    `policy_`/`yolo_`/`dino_`, so the 14 perception_v2 checkpoints
    (`v2_*.pt`, 2026-08-26) resolved to a stage-root path that does not
    exist and the live-control UI answered "policy weights not found" for
    every one of them. Adding another prefix would only postpone that to the
    next naming round; the directory a checkpoint sits in is the fact, and
    the prefix table is now just the fast path for a file that does not
    exist yet (a training script's `--out`)."""
    stage = stage or default_stage()
    root = stage_dir("models", stage)
    flat = root / name
    if flat.exists():
        return flat
    kind = kind_of(name)
    if kind:
        return root / KIND_DIRS[kind] / name
    found = next((root / sub / name for sub in KIND_DIRS.values()
                  if (root / sub / name).exists()), None)
    return found or flat


def kind_dir(kind: str, stage: str | None = None) -> Path:
    """`data/models/<stage>/<kind-dir>/` - what a file browser should open
    to when picking a checkpoint of `kind`."""
    return stage_dir("models", stage) / KIND_DIRS.get(kind, "")


def model_ref(path) -> str:
    """`data/models/hybrid/policies/policy_x.pt` -> `hybrid/policies/policy_x`.

    The short form the UIs show and accept (2026-08-24). A full absolute path
    in a text field is mostly redundant prefix and suffix - what actually
    varies between two runs is the stage, the kind, and the name, which is
    exactly what this keeps. Round-trips with `model_from_ref`."""
    path = Path(path)
    try:
        rel = path.relative_to(DATA_ROOT / "models")
    except ValueError:
        return str(path)                      # outside the layout: show as-is
    return str(rel.with_suffix("")) if rel.suffix == ".pt" else str(rel)


def model_from_ref(ref: str, stage: str | None = None) -> Path:
    """`hybrid/policies/policy_x` -> `data/models/hybrid/policies/policy_x.pt`.

    Accepts a full path unchanged, so an absolute path pasted in still works;
    accepts a bare name by routing it through `model_path` for the active
    stage. `.pt` is optional everywhere."""
    ref = str(ref).strip()
    if not ref:
        raise ValueError("no model given")
    p = Path(ref)
    if p.is_absolute() or ref.startswith("data/"):
        return p if p.suffix else p.with_suffix(".pt")
    parts = p.parts
    if len(parts) >= 2:                       # <stage>/<kind-dir>/<name>
        cand = DATA_ROOT / "models" / p
        return cand if cand.suffix else cand.with_suffix(".pt")
    name = p.name if p.suffix else f"{p.name}.pt"
    return model_path(name, stage)          # None -> the active stage


def cache_path(episode: str, stage: str | None = None) -> Path:
    return stage_dir("policy_cache", stage) / f"{episode}.jsonl"


#: Candidate checkpoint filenames per detector kind, best first. Stages name
#: their checkpoints differently (`mvp` has one single-class head, `hybrid`
#: has one head per ring class), so a single hardcoded default would point at
#: a non-existent file in every stage but one.
#: Checkpoint kind -> subdirectory under `data/models/<stage>/`.
#: `data/models/hybrid/` had reached nine files of three different kinds and
#: gains three more per retrain; grouping by kind keeps a stage browsable and
#: makes "every policy in this stage" a directory listing rather than a glob
#: over a mixed folder.
#:
#: Deliberately two levels, not three: architecture (vector/hybrid/frame) is
#: already in the filename *and* inside the checkpoint (`load_policy`
#: dispatches on `checkpoint["kind"]`), so a `policies/vector/` level would
#: add nesting without information - and would separate the `_pooled` and
#: `_perclass` variants that exist to be compared against each other.
KIND_DIRS = {"yolo": "yolo", "head": "heads", "policy": "policies"}

#: Filename prefix -> kind, so `model_path("yolo_2class.pt", stage)` routes
#: itself and every existing call site keeps working unchanged.
_PREFIX_KIND = (("policy_", "policy"), ("yolo_", "yolo"), ("dino_", "head"))

MODEL_CANDIDATES = {
    "head": ("dino_head_current.pt", "dino_mlp_full.pt", "dino_linear_full.pt"),
    "yolo": ("yolo_2class.pt", "yolo_nano_full.pt", "yolo_small_full.pt"),
    "policy": ("policy_hybrid_h8_clean.pt", "policy_resnet18_h8_optimal.pt"),
}

#: Kinds resolved by "newest file matching this glob" rather than by an
#: ordered candidate list. Policies accumulate one checkpoint per experiment
#: and there is no semantic ordering among them - a hardcoded list goes stale
#: the moment a new one is trained, which is exactly how the topk3 pair ended
#: up invisible in the UI. Detector kinds keep their ordered lists, where the
#: preference *is* semantic (a two-class head beats a single-class one).
MODEL_GLOBS = {"policy": "*.pt"}


def default_model(kind: str, stage: str | None = None) -> Path:
    """Best existing checkpoint of `kind` in `stage`.

    For globbed kinds that is the most recently written match; otherwise the
    first candidate that exists. Falls back to a plausible name when nothing
    exists, so the UI shows something readable and reports a missing file
    only when it is actually used.

    Still no cross-stage fallback - everything is looked for inside `stage`."""
    # resolved once, so every lookup below is answered by the same stage even
    # if `stages.json` changes underneath a slow call.
    stage = stage or default_stage()
    root = stage_dir("models", stage)
    directory = kind_dir(kind, stage)
    pattern = MODEL_GLOBS.get(kind)
    if pattern:
        # both locations, so a partly-migrated stage still resolves. The
        # kind DIRECTORY is globbed by extension - everything in
        # `policies/` is a policy whatever it is called, and the earlier
        # `policy_*.pt` pattern made all 14 `v2_*` checkpoints invisible to
        # the UI in exactly the way the topk3 pair once was. The flat root
        # keeps the prefix, since there a bare `*.pt` would sweep up the
        # yolo and dino checkpoints of an un-migrated stage.
        found = sorted([*directory.glob(pattern), *root.glob(f"{kind}_*.pt")],
                       key=lambda p: p.stat().st_mtime, reverse=True)
        if found:
            return found[0]
    candidates = MODEL_CANDIDATES.get(kind, ())
    for name in candidates:
        resolved = model_path(name, stage)
        if resolved.exists():
            return resolved
    return directory / (candidates[0] if candidates else "")
