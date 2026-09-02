"""Detector checkpoints: discovery, identity, and validation (2026-08-26).

A stage holds more than one detector generation at a time. As of tonight:

    data/models/hybrid/yolo/yolo_2class.pt        heads/dino_head_{cls}.pt
    data/models/hybrid/yolo/yolo_2class_lab2.pt   heads_lab2/dino_head_{cls}.pt

The second was trained on an enlarged label set and measured essentially
flat (38.9% -> 38.1% current-ring detection over 4115 held-out frames), with
a possible ring-choice gain on 15 labelled frames that is evidence of
nothing either way. Deciding whether it is actually better means putting
both on the SAME frame and looking - which is why the timeline screen needs
to pick them, and why this module exists rather than a second copy of the
same globbing in each screen that wants it.

## The two halves are separate on purpose

YOLO weights and head weights are trained by separate scripts and a mixed
pairing - new detector, old heads - is a legitimate thing to want on screen,
because it is what isolates which half of a generation moved. So they are
two independent selections here, never one "generation" dropdown.

## References, not paths

A checkpoint is named by its **stage-relative ref** (`yolo/yolo_2class.pt`,
`heads_lab2/dino_head_{cls}.pt`), which is exactly the string
`scripts/perception/run.py` takes for `--yolo-weights`/`--head-template`.
One spelling reaches the timeline's showcase, the cache runner's subprocess
and a saved preference, so a comparison seen on screen can be re-emitted
with no translation step in between.

## Fingerprints are lazy

A stage holds ~70 MB of YOLO checkpoints and `DetectorConfigPanel` is built
three times per timeline screen, where construction time is already the
tracked problem (docs/deprecated/sessions/UI_PERFORMANCE.md). So discovery is a directory
listing, and the md5 is computed only for the checkpoint actually selected -
which is the only one whose identity anybody needs to see. Memoised on
(path, mtime, size), so a retrain in place invalidates it.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from mountnav.stages import default_stage, stage_dir

#: Ring classes a two-class head set covers.
CLASSES = ("current", "next")

#: `{cls}` is substituted per class, matching `run.py --head-template`.
CLS = "{cls}"

#: How much of an md5 to show - 8 hex chars distinguishes every checkpoint
#: this project has produced, and matches `viewer.variants.FINGERPRINT_CHARS`
#: so a live model and an emitted cache's lineage read the same.
FINGERPRINT_CHARS = 8

_MD5: dict[tuple[str, int, int], str] = {}


def fingerprint(path: Path | str) -> str:
    """Short md5 of one checkpoint, or "" when it is not there.

    Memoised on (path, mtime, size) rather than on the path alone: a
    retrain writes to the same filename, and a stale fingerprint is worse
    than none - it would state, confidently, that two different detectors
    are the same one.
    """
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return ""
    key = (str(p), st.st_mtime_ns, st.st_size)
    cached = _MD5.get(key)
    if cached is None:
        try:
            cached = hashlib.md5(p.read_bytes()).hexdigest()
        except OSError:
            return ""
        _MD5[key] = cached
    return cached[:FINGERPRINT_CHARS]


@dataclass(frozen=True)
class WeightsId:
    """One selectable checkpoint (YOLO) or head set, by stage-relative ref."""
    kind: str                       # "yolo" | "heads"
    ref: str                        # e.g. "heads_lab2/dino_head_{cls}.pt"
    stage: str
    #: `{class: path}` for heads, `{"": path}` for a single YOLO checkpoint.
    paths: tuple[tuple[str, Path], ...]

    @property
    def exists(self) -> bool:
        # `is_file`, not `exists`: an empty or truncated ref resolves to a
        # DIRECTORY (the stage's model root), which exists happily and would
        # have reported a valid selection that loads nothing
        return bool(self.paths) and all(p.is_file() for _c, p in self.paths)

    @property
    def classes(self) -> tuple[str, ...]:
        return tuple(c for c, _p in self.paths if c)

    def fingerprint(self) -> str:
        """Identity of everything in this selection, in class order. Empty
        only when nothing here is readable."""
        parts = [fingerprint(p) for _c, p in self.paths]
        return "+".join(p for p in parts if p)

    @property
    def label(self) -> str:
        """What a combobox shows. The ref alone, because a fingerprint here
        would cost an md5 per entry at panel-construction time - it is
        rendered beside the box for the SELECTED entry instead
        (`describe`)."""
        missing = "" if self.exists else "   (missing)"
        classes = f"   [{', '.join(self.classes)}]" if len(self.classes) == 1 else ""
        return f"{self.ref}{classes}{missing}"

    def describe(self) -> str:
        """One line naming what is actually loaded, fingerprint included.

        Shown wherever this selection is in force. A setting that changes
        behaviour and is not on screen drifts silently and invalidates the
        comparison it was set up for - which is the same lesson the emitted
        variants' identity hole taught (`viewer.variants`)."""
        if not self.paths:
            return "nothing selected"
        if not self.exists:
            missing = ", ".join(str(p) for _c, p in self.paths if not p.is_file())
            return f"MISSING: {missing}"
        return f"{self.ref}  [{self.fingerprint()}]"


def ref_of_label(text: str) -> str:
    """A combobox entry back to its stage-relative ref.

    `WeightsId.label` appends annotations for the reader ("(missing)", the
    class list of a single-class set) that are not part of the ref - and
    every box offering these is editable, so a hand-typed ref arrives here
    too and must pass through untouched. Lives here, next to `label`, so the
    two halves of the round-trip cannot drift.
    """
    return str(text or "").split("   ")[0].strip()


def _models_root(stage: str) -> Path:
    return stage_dir("models", stage)


def discover_yolo(stage: str | None = None) -> list[WeightsId]:
    """Every YOLO checkpoint in the stage, newest first.

    Newest first because the reason to open this list is usually a detector
    that was just trained; alphabetical would bury it among seven older
    ones.

    `stage=None` means the stage `data/stages.json` declares active,
    resolved now (`mountnav.stages.default_stage`).
    """
    stage = stage or default_stage()
    directory = _models_root(stage) / "yolo"
    if not directory.is_dir():
        return []
    found = sorted(directory.glob("*.pt"), key=lambda p: p.stat().st_mtime,
                   reverse=True)
    return [WeightsId(kind="yolo", ref=f"yolo/{p.name}", stage=stage,
                      paths=(("", p),)) for p in found]


def discover_head_sets(stage: str | None = None) -> list[WeightsId]:
    """Every head SET in the stage, as `{cls}` templates, newest first.

    A set, not a file: v2 runs one head per ring class and the pairing is
    what makes a decision, so offering eleven individual `.pt` files would
    make the only valid selections a matter of the user pairing suffixes by
    eye. Sets are found by their `current` member and matched to a `next`
    member with the same suffix; a set with only one class is still offered
    (the `mvp` stage has exactly one head) and reports which class it covers.
    """
    stage = stage or default_stage()
    root = _models_root(stage)
    if not root.is_dir():
        return []
    out: list[tuple[float, WeightsId]] = []
    for directory in sorted(root.glob("heads*")):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("dino_head_current*.pt")):
            suffix = path.name[len("dino_head_current"):-len(".pt")]
            paths = []
            for cls in CLASSES:
                cand = directory / f"dino_head_{cls}{suffix}.pt"
                if cand.exists():
                    paths.append((cls, cand))
            if not paths:
                continue
            ref = f"{directory.name}/dino_head_{CLS}{suffix}.pt"
            newest = max(p.stat().st_mtime for _c, p in paths)
            out.append((newest, WeightsId(kind="heads", ref=ref, stage=stage,
                                          paths=tuple(paths))))
    return [w for _t, w in sorted(out, key=lambda t: t[0], reverse=True)]


def resolve(ref: str, stage: str | None = None) -> WeightsId:
    """A ref to the checkpoints it names, WITHOUT requiring them to exist.

    Non-existence is reported by `WeightsId.exists`/`describe` rather than
    raised, because a stage that has not trained a head yet still has to
    open its panels - and because saying which path is missing is more
    useful than refusing to construct the answer. Deliberately no
    cross-stage fallback (`mountnav.stages`): a silent one is how "which
    labels was this trained on" became unanswerable.
    """
    stage = stage or default_stage()
    ref = str(ref or "").strip()
    root = _models_root(stage)
    if not ref:
        return WeightsId(kind="yolo", ref="", stage=stage, paths=())
    if CLS in ref:
        paths = tuple((cls, root / ref.replace(CLS, cls)) for cls in CLASSES)
        # a template naming a class that was never trained resolves to the
        # classes that WERE, so a single-class stage is usable
        present = tuple((c, p) for c, p in paths if p.exists())
        return WeightsId(kind="heads", ref=ref, stage=stage,
                         paths=present or paths)
    return WeightsId(kind="yolo", ref=ref, stage=stage, paths=(("", root / ref),))


def default_yolo_ref(stage: str | None = None) -> str:
    """The operating point's YOLO, not the newest one.

    `yolo_2class.pt` is what every emitted detection cache and every v2
    policy checkpoint was built against; opening on whatever was trained
    most recently would quietly compare a candidate against itself."""
    stage = stage or default_stage()
    if (_models_root(stage) / "yolo" / "yolo_2class.pt").exists():
        return "yolo/yolo_2class.pt"
    found = discover_yolo(stage)
    return found[0].ref if found else "yolo/yolo_2class.pt"


def default_heads_ref(stage: str | None = None) -> str:
    """The operating point's head set, for the same reason."""
    stage = stage or default_stage()
    plain = f"heads/dino_head_{CLS}.pt"
    if resolve(plain, stage).exists:
        return plain
    found = discover_head_sets(stage)
    return found[0].ref if found else plain
