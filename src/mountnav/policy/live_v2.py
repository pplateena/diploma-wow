"""Live feature production for a perception_v2 policy (2026-08-26).

`policy/live.py`'s `PolicyFeatureRuntime` is v1's: it rebuilds a
`cache_row` per tick and hands it to `features.FeatureState`, which makes
the perception decision while building the vector. A v2 checkpoint has no
`FeatureConfig` at all — its meta carries a `feature_spec` (a list of
column names), a `detections` variant name, and a named gate — so the v1
runtime cannot load one. Before this module `build_feature_runtime` raised
`KeyError: 'feature_config'` on every one of the 14 v2 checkpoints, i.e.
none of them could be flown.

Three properties this is built around, each of which the project has been
bitten by before:

**One feature implementation.** `features_v2.FeatureBuilder` is the same
object training used (`policy/training_v2.build_matrix` constructs one per
episode). Nothing here re-derives a column. Training fed it a
`detections.jsonl` row; live feeds it `detection_row(Detection)`, which is
`dataclasses.asdict` over the frozen stage-4 type — the same field names
`record.write_detections` serialises, guaranteed to track the dataclass
rather than a second hand-written copy of its shape.
`tests/test_policy_live_v2.py` pins the two against each other by writing a
real `detections.jsonl` and comparing row for row.

**The sensor is the checkpoint's, not the UI's.** `emit.py` derives the
variant directory name FROM the `SelectParams`, so the name in
`meta["detections"]` identifies one exact decision rule; the params
themselves are stored verbatim in that directory's `meta.json` and are
reconstructed from it here. Flying against `SelectParams()`'s own defaults
instead would be a different sensor with the same name — the defaults
differ from what `emit.py` actually ran (`label_bonus` 0.0 vs 0.05,
`min_mass` () vs the derived floors), and the floors are the parameter the
devlog measured collapsing `current` hit rate 86.9% -> 45.2% when set
wrongly against `patch_min_score=0.98`. A missing `meta.json` is therefore
an error, never a fallback to defaults.

**Gate columns are re-resolved BY NAME**, exactly as
`training_v2.gate_columns` documents: a `FeatureSpec` is an arbitrary list,
so a stale index gates the image branch on whatever column happens to sit
there — no error, no wrong shape, just a policy quietly multiplying pixels
by a ring's v-coordinate. Disagreement with the checkpoint's stored
`gate_cols` raises here rather than warning.

Detector-weight drift is the one hazard reported rather than refused. The
observation set's `md5`s travel in the variant's `lineage`, so a head
retrained since the detections were emitted is detectable — but it is
recoverable information, not a corrupt state, and refusing to fly on a path
that cannot be tested offline is the worse failure. Every mismatch is
logged as `SENSOR MISMATCH` and lands in `provenance`, which the UI writes
into the episode manifest, so a flight flown against drifted weights stays
identifiable afterwards.
"""
from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from mountnav.policy.features_v2 import FeatureBuilder, FeatureSpec
from mountnav.policy.training_v2 import DETECTIONS_ROOT, detections_dir, gate_columns
from mountnav.schemas import Frame
from mountnav.stages import default_model, default_stage, model_path

CLASSES = ("current", "next")


# ---------------------------------------------------------------------------
# Detection -> the row FeatureBuilder reads
# ---------------------------------------------------------------------------
def detection_row(det) -> dict:
    """A stage-4 `Detection` as the plain dict `FeatureBuilder.step` takes.

    `asdict` rather than a hand-written mapping: `record.write_detections`
    already names these fields once, and a second literal copy here would
    be free to drift from the frozen dataclass without any test noticing —
    which is the whole class of bug (`policy/features.py` re-deriving what
    `policy/live.py` had already computed) that perception_v2 exists to
    remove. `read_path` reads dicts, sequences and dataclasses through one
    accessor, so `uv` arriving as a tuple here and a list from JSON is read
    identically.
    """
    return asdict(det)


# ---------------------------------------------------------------------------
# the recorded decision set
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DetectionSet:
    """What `data/detections/<stage>/<variant>/meta.json` says was run."""
    variant: str
    directory: Path
    params: object                  # SelectParams, imported lazily
    config: object                  # PerceptionConfig, imported lazily
    lineage: dict


def load_detection_set(variant: str, stage: str | None = None,
                       root: Path = DETECTIONS_ROOT) -> DetectionSet:
    """Reconstruct the exact `SelectParams`/`PerceptionConfig` a variant used.

    Deliberately no default-params fallback when `meta.json` is missing: the
    variant NAME encodes the params (`scripts/perception/emit.py::
    variant_name`) but not reversibly — `min_mass` renders to two centipoint
    integers and `mass`/`label_bonus` to abbreviations — so a reconstruction
    from the name alone would be a guess wearing the name of a measurement.

    `stage=None` means the stage `data/stages.json` declares active. It used
    to mean a hardcoded `"mvp"`, so a checkpoint that recorded no stage of
    its own was sent to `data/detections/mvp/<variant>/` — an archived tree
    the variant is not in — and the (correct) refusal above then read as a
    missing file.
    """
    from mountnav.perception_v2.config import PerceptionConfig
    from mountnav.perception_v2.select import SelectParams

    # resolved here, not in `training_v2.detections_dir`: the v2 generation
    # stays exactly as it was so its runs remain reproducible.
    directory = detections_dir(variant, stage or default_stage(), root)
    meta_path = directory / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(
            f"no {meta_path} — the policy was trained on detection variant "
            f"{variant!r} and its SelectParams cannot be reconstructed without "
            f"it. Re-run scripts/perception/emit.py for this variant rather "
            f"than flying against SelectParams' own defaults, which are a "
            f"different sensor (label_bonus 0.0 vs 0.05, no admission floors).")
    meta = json.loads(meta_path.read_text())

    sp = dict(meta.get("select_params") or {})
    if not sp:
        raise ValueError(f"{meta_path} carries no 'select_params'")
    sp["min_mass"] = tuple((str(c), float(v)) for c, v in sp.get("min_mass", ()))
    params = SelectParams(**sp)

    lineage = dict(meta.get("lineage") or {})
    observe = lineage.get("observe_config")
    # PerceptionConfig is the CAPTURE floor (conf/iou/max_det), which decides
    # what the observations even contained. `run.py --yolo-iou` can move it,
    # so it is read back rather than assumed.
    config = PerceptionConfig(**observe) if observe else PerceptionConfig()
    return DetectionSet(variant=variant, directory=directory, params=params,
                        config=config, lineage=lineage)


# ---------------------------------------------------------------------------
# dispatch + plan
# ---------------------------------------------------------------------------
def perception_generation(meta: dict) -> str:
    """`"v1"` or `"v2"`, decided from the checkpoint's own meta.

    Never from a flag the user has to remember: a policy flown against the
    wrong feature generation produces a plausible-looking vector of the
    wrong shape or, worse, the right shape with different semantics.
    `perception: "v2"` is what `train_policy_v2.py` writes; `feature_spec`
    is checked too so a hand-assembled checkpoint that carries the vector
    but not the label still routes correctly.
    """
    meta = meta or {}
    if str(meta.get("perception", "")) == "v2" or "feature_spec" in meta:
        return "v2"
    if "feature_config" in meta:
        return "v1"
    raise ValueError(
        "checkpoint meta carries neither 'feature_spec' (perception_v2) nor "
        "'feature_config' (v1), so its feature vector cannot be rebuilt; "
        f"keys present: {sorted(meta)}")


def resolve_gate_cols(spec: FeatureSpec, meta: dict,
                      stored: tuple[int, ...]) -> tuple[int, ...]:
    """Gate column indices, re-derived from names, checked against `stored`.

    The hazard `training_v2.gate_columns` documents, one step further along:
    the checkpoint stores INDICES, and an index is only meaningful against
    the column list it was computed from. Re-resolving by name and comparing
    turns "the spec and the gate silently disagree" into a load-time error.
    A mismatch means the saved indices point somewhere else in this spec, so
    the model would be multiplying its image branch by an arbitrary column —
    not a warning, because there is no correct way to proceed.
    """
    stored = tuple(int(i) for i in (stored or ()))
    gate = meta.get("gate")
    names = tuple(meta.get("gate_col_names") or ())

    if gate is not None:
        resolved = gate_columns(spec, str(gate), float(meta.get("gate_tau", 0.30)))
    elif names:
        # no gate NAME recorded (a hand-built checkpoint): resolve the column
        # names themselves, which is the same lookup one level down
        missing = [n for n in names if n not in spec.columns]
        if missing:
            raise ValueError(f"gate columns {missing} are not in the spec: "
                             f"{list(spec.columns)}")
        resolved = tuple(sorted(spec.columns.index(n) for n in names))
    elif not stored:
        return ()
    else:
        raise ValueError(
            f"checkpoint gates on columns {stored} but records neither 'gate' "
            f"nor 'gate_col_names', so they cannot be re-resolved by name")

    if resolved != stored:
        raise ValueError(
            f"gate columns disagree: checkpoint stored {stored}, re-resolving "
            f"{gate!r} against this spec gives {resolved}.\n"
            f"  stored names:   {list(names)}\n"
            f"  resolved names: {[spec.columns[i] for i in resolved]}\n"
            f"  spec:           {list(spec.columns)}")
    # `gate_col_names` is written alongside the indices by
    # `train_policy_v2.py`; if the two ever disagree the checkpoint is
    # internally inconsistent and neither can be trusted. Order is not
    # compared - `gate_columns` sorts by index, the names are listed in gate
    # declaration order.
    if names and set(names) != {spec.columns[i] for i in resolved}:
        raise ValueError(
            f"gate column names disagree: checkpoint stored {list(names)}, "
            f"indices {resolved} name {[spec.columns[i] for i in resolved]}")
    return resolved


def _md5(path: Path) -> str | None:
    return hashlib.md5(path.read_bytes()).hexdigest() if path.exists() else None


@dataclass(frozen=True)
class V2Plan:
    """Everything decided from a checkpoint BEFORE any model is loaded.

    Split out so the whole resolution — spec, normalization, gate check,
    detection variant, detector weights — is testable on CPU with no GPU,
    no ultralytics and no DINOv2, which is the only way any of this can be
    verified at all given the live path cannot be exercised offline.
    """
    stage: str
    spec: FeatureSpec
    mean: np.ndarray
    std: np.ndarray
    gate_cols: tuple[int, ...]
    detections: DetectionSet
    yolo_path: Path
    head_paths: dict[str, Path]
    #: The gate as the checkpoint names it, carried so a flight's manifest
    #: can answer "which gate" without re-opening the .pt.
    gate: str | None = None
    gate_alpha: float | None = None
    gate_tau: float | None = None
    #: Lines worth saying out loud at session start; `SENSOR MISMATCH`-
    #: prefixed ones mean the live detectors are not the ones that produced
    #: the training features.
    notes: tuple[str, ...] = ()

    @property
    def mismatches(self) -> tuple[str, ...]:
        return tuple(n for n in self.notes if n.startswith("SENSOR MISMATCH"))

    def provenance(self) -> dict:
        """Flat, JSON-safe summary for the episode manifest, so a flight is
        still attributable to a sensor after the log scrolls away."""
        return {
            "perception": "v2",
            "stage": self.stage,
            "detections": self.detections.variant,
            # The gate by NAME, not only as resolved indices. "which gate did
            # that flight use" is a question a comparison asks constantly, and
            # answering it from `gate_cols` requires the spec in hand.
            "gate": self.gate,
            "gate_alpha": self.gate_alpha,
            "gate_tau": self.gate_tau,
            "select_params": {k: (list(map(list, v)) if k == "min_mass" else v)
                              for k, v in vars(self.detections.params).items()},
            "observe_config": {k: getattr(self.detections.config, k)
                               for k in ("yolo_conf", "yolo_iou", "yolo_max_det")},
            "feature_spec": self.spec.to_dict(),
            "gate_cols": list(self.gate_cols),
            "gate_col_names": [self.spec.columns[i] for i in self.gate_cols],
            "yolo_weights": str(self.yolo_path),
            "head_weights": {c: str(p) for c, p in self.head_paths.items()},
            "sensor_mismatches": list(self.mismatches),
        }


def plan_v2(meta: dict, stored_gate_cols=(), input_dim: int | None = None,
            stage: str | None = None,
            det_root: Path = DETECTIONS_ROOT) -> V2Plan:
    """Resolve a v2 checkpoint's meta into everything the live loop needs.

    Pure apart from reading `meta.json` and hashing weight files — no torch,
    no detector construction, so it can be asserted on directly.
    """
    # The checkpoint's own stage first, then the stage `data/stages.json`
    # declares active. Never a literal: this line read `or DEFAULT_STAGE`
    # ("mvp") until 2026-08-27, so a gen5 checkpoint that recorded no stage
    # went looking for its detections under the archived tree.
    stage = stage or meta.get("stage") or default_stage()
    spec = FeatureSpec.from_dict(meta["feature_spec"])
    mean = np.asarray(meta["norm_mean"], dtype=np.float32)
    std = np.asarray(meta["norm_std"], dtype=np.float32)
    if len(mean) != spec.base_dim or len(std) != spec.base_dim:
        raise ValueError(f"normalization is {len(mean)}-d but the spec has "
                         f"{spec.base_dim} columns")
    if input_dim is not None and input_dim != spec.dim:
        raise ValueError(f"policy takes {input_dim} inputs but the spec builds "
                         f"{spec.base_dim} x {spec.history} = {spec.dim}")

    gate_cols = resolve_gate_cols(spec, meta, stored_gate_cols)
    # Third guard, cheap and independent of the other two: the gate reads
    # these straight out of the normalized tensor and multiplies by them, so
    # a z-scored column arrives centred on the training mix. `gate_columns`
    # checks the spec says flag; this checks the SAVED statistics agree.
    for i in gate_cols:
        if float(mean[i]) != 0.0 or float(std[i]) != 1.0:
            raise ValueError(
                f"gate column {spec.columns[i]!r} carries normalization "
                f"(mean {mean[i]}, std {std[i]}) — the gate multiplies the "
                f"image branch by it raw and needs [0, 1]")

    variant = meta.get("detections")
    if not variant:
        raise ValueError("v2 checkpoint records no 'detections' variant, so "
                         "the detector settings it trained on are unknown")
    det = load_detection_set(str(variant), stage, det_root)

    notes: list[str] = [
        f"perception_v2: detections {variant!r} "
        f"(p={det.params.patch_min_score} mass={det.params.mass} "
        f"lb={det.params.label_bonus} floors={dict(det.params.min_mass)})",
        f"vector: {spec.base_dim} columns x history {spec.history} = {spec.dim}",
        f"gate: {meta.get('gate')!r} alpha={meta.get('gate_alpha')} -> "
        f"{[spec.columns[i] for i in gate_cols] or 'none (ungated)'}",
    ]

    yolo_path, head_paths, weight_notes = _resolve_weights(det, stage)
    notes.extend(weight_notes)
    return V2Plan(stage=stage, spec=spec, mean=mean, std=std, gate_cols=gate_cols,
                  detections=det, yolo_path=yolo_path, head_paths=head_paths,
                  gate=meta.get("gate"), gate_alpha=meta.get("gate_alpha"),
                  gate_tau=meta.get("gate_tau"), notes=tuple(notes))


def _resolve_weights(det: DetectionSet, stage: str):
    """The detector weights named by the variant's lineage, hash-checked.

    Resolved by the NAME the observations recorded, not by
    `default_model()`: the stage's default can move under a retrain while
    the recorded detections stay exactly what they were, and then the policy
    would be flown against a sensor it never saw with nothing in the log
    saying so.
    """
    lineage = det.lineage
    notes: list[str] = []

    y = lineage.get("yolo") or {}
    yolo_path = (model_path(f"yolo/{y['name']}", stage) if y.get("name")
                 else default_model("yolo", stage))
    if not yolo_path.exists():
        raise FileNotFoundError(
            f"YOLO weights {yolo_path} from the detection lineage are missing; "
            f"the detections in {det.directory} were produced by them")
    if y.get("md5") and _md5(yolo_path) != y["md5"]:
        notes.append(f"SENSOR MISMATCH: {yolo_path} has changed since the "
                     f"detections were emitted (md5 {_md5(yolo_path)} != "
                     f"{y['md5']}) — the policy is being fed a different YOLO")

    head_paths: dict[str, Path] = {}
    heads = lineage.get("heads") or {}
    for cls in CLASSES:
        entry = heads.get(cls)
        name = (entry or {}).get("name") or f"dino_head_{cls}.pt"
        path = model_path(f"heads/{name}", stage)
        if not path.exists():
            if entry:
                raise FileNotFoundError(
                    f"head weights {path} from the detection lineage are missing")
            continue                       # a stage that never had this class
        head_paths[cls] = path
        if entry and entry.get("md5") and _md5(path) != entry["md5"]:
            notes.append(f"SENSOR MISMATCH: {path} has changed since the "
                         f"detections were emitted (md5 {_md5(path)} != "
                         f"{entry['md5']}) — the {cls!r} head is not the one "
                         f"the policy trained against")
    if not head_paths:
        raise FileNotFoundError(f"no DINO heads found for stage {stage!r}")
    return yolo_path, head_paths, notes


# ---------------------------------------------------------------------------
# the live runtime
# ---------------------------------------------------------------------------
class FeatureRuntimeV2:
    """Per-tick vector for a perception_v2 policy.

    Same interface as v1's `PolicyFeatureRuntime` (`.step(frame) ->
    (dim,) float32`) so both live loops take either without knowing which.
    `detection_source(frame) -> row dict` is injected, so a test drives the
    real builder, the real normalization and the real history stacking with
    no model in the process.
    """

    def __init__(self, spec: FeatureSpec, mean, std, detection_source,
                 provenance: dict | None = None) -> None:
        self.spec = spec
        self.mean = np.asarray(mean, dtype=np.float32)
        self.std = np.asarray(std, dtype=np.float32)
        self.detection_source = detection_source
        self.provenance = provenance or {}
        self.builder = FeatureBuilder(spec)
        self._history: deque = deque(maxlen=spec.history)
        #: The row the last `step` read, in `detections.jsonl` shape. The
        #: live loops write it into the `policy.jsonl` sidecar: recording
        #: `perception=None` was the specific gap `perception_v2/record.py`
        #: names ("no flight could ever be re-read at the perception level
        #: and every 'why did it steer there' was answered by inference"),
        #: and with a real `Perceiver` running live there is finally
        #: something to record.
        self.last_detection: dict | None = None

    def reset(self) -> None:
        """Episode boundary. The derived columns hold real state (`@cur.age`
        counts from the last sighting, `@facing_delta` keeps a window), and
        carrying it into a new flight trains — or here, flies — on a
        discontinuity that cannot occur."""
        self.builder.reset()
        self._history.clear()
        self.last_detection = None

    def step(self, frame: Frame) -> np.ndarray:
        """(base_dim * history,) normalized float32 for this tick.

        `frame.t_capture` is the clock, matching training's `Tick.t_tick` —
        the recorder writes one from the other, so the derived columns'
        seconds mean the same thing offline and live.
        """
        det = self.detection_source(frame)
        self.last_detection = det
        base = (self.builder.step(frame.t_capture, det, frame.telem)
                - self.mean) / self.std
        if not self._history:
            # clamp exactly like `features_v2.stack_history`, which repeats
            # row 0 for indices before the episode start
            self._history.extend([base] * self.spec.history)
        else:
            self._history.append(base)
        return np.concatenate(list(self._history)).astype(np.float32)


def build_perceiver(plan: V2Plan, device: str):
    """The `Perceiver` the plan names — same detectors, same capture config,
    same `SelectParams` that produced the training detections."""
    from mountnav.perception.trained_head import TrainedHeadDetector, load_head
    from mountnav.perception.yolo_head import YoloRingDetector
    from mountnav.perception_v2.pipeline import Perceiver

    # target_class=None: `Observer` reads every box and lets `select()` weigh
    # the class label as evidence; filtering here would re-introduce the
    # class gate perception_v2 removed.
    yolo = YoloRingDetector(plan.yolo_path, device=device, target_class=None)
    heads = {cls: TrainedHeadDetector(load_head(p), device=device)
             for cls, p in plan.head_paths.items()}
    return Perceiver(yolo, heads, config=plan.detections.config,
                     params=plan.detections.params)


def build_feature_runtime_v2(policy, device: str, stage: str | None = None,
                             on_log=None, detection_source=None,
                             det_root: Path = DETECTIONS_ROOT) -> FeatureRuntimeV2:
    """Live feature runtime for a perception_v2 checkpoint.

    `stage` defaults to the one recorded in the checkpoint, for the same
    reason the v1 builder does it: a policy flown against another stage's
    detectors is being handed an input distribution it never saw.
    `detection_source` is injectable so the whole runtime can be exercised
    without a GPU.
    """
    plan = plan_v2(policy.meta, stored_gate_cols=getattr(policy, "gate_cols", ()),
                   input_dim=getattr(policy, "input_dim", None), stage=stage,
                   det_root=det_root)
    for note in plan.notes:
        if on_log is not None:
            on_log(note)

    if detection_source is None:
        perceiver = build_perceiver(plan, device)

        def detection_source(frame: Frame) -> dict:
            return detection_row(perceiver.perceive(frame))

    return FeatureRuntimeV2(plan.spec, plan.mean, plan.std, detection_source,
                            provenance=plan.provenance())
