"""Detector selection panel + builder for the timeline screen's live
"select prediction method and vars" feature - replaces scripts/
view_episode.py's CLI-only, restart-to-change flags. Reuses the exact same
detector classes/defaults everything else in this project uses
(`HsvRingDetector`, `DinoRingDetector`, `TrainedHeadDetector`,
`YoloRingDetector`) - no new detection logic here.

Split in two on purpose: `DetectorConfigPanel.get_config()` only ever runs
on the main thread (it reads Tk `StringVar`s, which aren't safe to touch
from another thread); the plain-dict config it returns is then handed to
`build_detector()`, a pure function with no Tk involved, safe to call from
a background thread - DINOv2 construction loads a real model and shouldn't
block the UI (same pattern as `mountnav.recorder.ui`'s worker threads).

## Choosing which v2 detector runs (2026-08-26)

A stage holds more than one detector generation at a time, and deciding
whether a new one is better means putting both on the same frame. So the
`v2` kind selects its **YOLO weights and its head set independently**
(`mountnav.viewer.weights`) - never as one "generation" dropdown, because a
mixed pairing is what isolates which half of a retrain moved.

`build_perceiver()` is the ONE place a `Perceiver` is built from a config.
The timeline's `decision` panel and its `showcase` overlay both go through
it; they used to be two copies, and the showcase's copy ignored the
configured weights entirely, so the boxes on screen could come from a
different detector than the verdict beside them.

Both selections are rendered with their md5 fingerprint - the same 8 hex
chars an emitted detection cache records in its `meta.json` lineage. A
setting that changes behaviour and is not visible on screen drifts silently
and invalidates the comparison it was set up for.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mountnav.perception.base import Detector
from mountnav.stages import default_model, default_stage, kind_dir, labels_path, stage_dir
from mountnav.perception.baseline_cv import HsvRingDetector
from mountnav.perception.dino_head import (
    DEFAULT_REGION_THRESHOLD, DEFAULT_SCORE_THRESHOLD, DinoRingDetector, load_centroids,
)
from mountnav.perception.trained_head import (
    DEFAULT_HEAD_PATH,
    DEFAULT_REGION_THRESHOLD as HEAD_DEFAULT_REGION_THRESHOLD,
    DEFAULT_SCORE_THRESHOLD as HEAD_DEFAULT_SCORE_THRESHOLD,
    DEFAULT_SIZE_THRESHOLD as HEAD_DEFAULT_SIZE_THRESHOLD,
    TrainedHeadDetector, load_head,
)
from mountnav.perception.yolo_head import DEFAULT_CONF_THRESHOLD as YOLO_DEFAULT_CONF_THRESHOLD
from mountnav.perception.yolo_head import YoloRingDetector
from mountnav.viewer.prefs import load_prefs, save_prefs
from mountnav.viewer.tk_utils import repaint_now
from mountnav.viewer.weights import (
    default_heads_ref, default_yolo_ref, discover_head_sets, discover_yolo,
    ref_of_label, resolve as resolve_weights,
)

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_FAIL = "#ff6060"

#: Preference sub-tree holding one entry per panel ROLE.
_PREFS_ROOT = "detector_panels"


def build_detector(config: dict) -> Detector | None:
    kind = config.get("kind", "none")
    if kind == "none":
        return None
    if kind == "hsv":
        return HsvRingDetector(
            tuple(config["hsv_lower"]), tuple(config["hsv_upper"]),
            close_kernel_px=config.get("close_kernel_px", 0),
            min_circularity=config.get("min_circularity", 0.0),
        )
    if kind == "dino":
        positive_centroid, negative_centroid = load_centroids(config["centroids_path"])
        return DinoRingDetector(
            positive_centroid, negative_centroid,
            score_threshold=config.get("score_threshold", DEFAULT_SCORE_THRESHOLD),
            region_threshold=config.get("region_threshold", DEFAULT_REGION_THRESHOLD),
        )
    if kind == "trained":
        head = load_head(config["head_path"])
        return TrainedHeadDetector(
            head,
            score_threshold=config.get("score_threshold", HEAD_DEFAULT_SCORE_THRESHOLD),
            region_threshold=config.get("region_threshold", HEAD_DEFAULT_REGION_THRESHOLD),
            size_threshold=config.get("size_threshold", HEAD_DEFAULT_SIZE_THRESHOLD),
        )
    if kind == "yolo":
        return YoloRingDetector(
            config["weights_path"],
            conf_threshold=config.get("conf_threshold", YOLO_DEFAULT_CONF_THRESHOLD),
        )
    if kind == "v2":
        # perception_v2: yolo + both heads observed raw, one decision per
        # class. Pinned to one class to fit the single-target `Detector`
        # protocol - see perception_v2.compat for what that discards.
        from mountnav.perception_v2.compat import PerceiverDetector
        return PerceiverDetector(build_perceiver(config),
                                 cls=config.get("class", "current"))
    raise ValueError(f"unknown detector kind: {kind!r}")


def config_models(config: dict) -> str:
    """The checkpoints a config names, fingerprinted - "" when it names none.

    v2 is the case that needs it: two detector generations both render as
    the kind `"v2"`, so a status line saying only the kind cannot tell a
    comparison's two halves apart. Reads the fingerprints `get_config()`
    already resolved rather than re-hashing, so the string describes the
    bytes that were loaded even if the file is retrained afterwards.
    """
    if config.get("kind") != "v2":
        path = (config.get("weights_path") or config.get("head_path")
                or config.get("centroids_path") or "")
        return Path(path).name if path else ""
    def _one(ref_key: str, fp_key: str) -> str:
        # show whichever half of the ref actually VARIES between generations:
        # the filename for yolo (`yolo/` is a fixed kind directory), the
        # directory for heads (their filename is always `dino_head_{cls}`,
        # and it is `heads/` vs `heads_lab2/` that says which set)
        ref = str(config.get(ref_key) or "")
        stem = Path(ref).stem
        name = stem if ref_key == "yolo_ref" else (
            Path(ref).parent.name + stem.replace("dino_head_{cls}", ""))
        fp = config.get(fp_key) or fingerprint_of(config, ref_key)
        return f"{name or '?'}[{fp or '?'}]"
    return f"{_one('yolo_ref', 'yolo_fingerprint')} + {_one('heads_ref', 'heads_fingerprint')}"


def fingerprint_of(config: dict, ref_key: str) -> str:
    """Fingerprint for a config's ref, resolved on demand - the fallback for
    a config assembled without going through `get_config()`."""
    ref = config.get(ref_key)
    if not ref:
        return ""
    return resolve_weights(str(ref), config.get("stage") or default_stage()).fingerprint()


def config_label(config: dict) -> str:
    """`kind`, plus which models - what a status line shows."""
    models = config_models(config)
    return f"{config.get('kind', 'none')}{'  ' + models if models else ''}"


def v2_select_params(config: dict):
    """`SelectParams` for a v2 config.

    **An admission floor is only valid for the `patch_min_score` it was
    derived at**: the floor is a threshold on mass, and the mass is a sum
    over cells above that score. `SelectParams`' own defaults are the p=0.98
    operating point (`patch_min_score=0.98`, `peak_frac=0.5`), which is the
    pair 0.20/0.40 was derived against - so they are left at their defaults
    here rather than restated, and the panel's defaults reproduce exactly the
    emitted variant `density_lb050_p098_pk050_cur020_nex040`.
    """
    from mountnav.perception_v2.select import SelectParams
    return SelectParams(
        mass=config.get("mass", "density"),
        label_bonus=config.get("label_bonus", 0.05),
        min_mass=tuple(config.get("min_mass",
                                  (("current", 0.20), ("next", 0.40)))))


def build_perceiver(config: dict):
    """The ONE place a `Perceiver` is constructed from a config dict.

    Both v2 consumers go through here - `build_detector`'s `v2` branch, which
    drives the timeline's *decision*, and the showcase's `DecisionPipeline`,
    which draws the boxes and patch grids. They used to be two copies, and
    the showcase's copy silently ignored the configured weights and loaded
    `yolo/yolo_2class.pt` + `heads/dino_head_{cls}.pt` unconditionally
    (2026-08-26). So the overlay could show one detector's candidates while
    the decision panel reported another's verdict, with nothing on screen
    saying so - the exact disagreement a model-comparison feature exists to
    rule out.

    One function is the structural guarantee: there is no second place for
    the two to drift apart. And because `Perceiver.perceive` keeps
    `last_observation`/`last_decision` from the same call that produced the
    emitted `Detection`, the boxes drawn and the verdict shown come out of
    one `observe()` + one `select()`, not two runs that merely used the same
    weights.
    """
    from mountnav.perception_v2.pipeline import Perceiver
    stage = config.get("stage") or default_stage()
    yolo_path = config.get("weights_path") or resolve_weights(
        config.get("yolo_ref") or default_yolo_ref(stage), stage).paths[0][1]
    yolo = YoloRingDetector(yolo_path)
    heads = {}
    head_set = resolve_weights(config.get("heads_ref") or default_heads_ref(stage),
                               stage)
    for cls in ("current", "next"):
        explicit = config.get(f"head_{cls}_path")
        hp = Path(explicit) if explicit else next(
            (p for c, p in head_set.paths if c == cls), None)
        if hp is not None and Path(hp).exists():
            heads[cls] = TrainedHeadDetector(load_head(hp))
    return Perceiver(yolo, heads, params=v2_select_params(config))


class DetectorConfigPanel:
    def __init__(self, parent, stage: str | None = None,
                 prefs_key: str = "") -> None:
        """`stage` selects which generation's checkpoints the defaults and
        the file browsers point at (`mountnav.stages`). No cross-stage
        fallback: if a stage has no head trained yet, the default path
        simply does not exist and `get_config()` says so, rather than
        silently loading another stage's model.

        `prefs_key` names this panel's ROLE ("decision", "fallback",
        "showcase"). Three panels exist per timeline screen and they hold
        different detectors on purpose - that is what a comparison IS - so
        each remembers its own selection, and a panel with no key remembers
        nothing at all."""
        self.stage = stage or default_stage()
        self.prefs_key = prefs_key
        self.frame = tk.Frame(parent, bg=_BG)
        self.kind_var = tk.StringVar(value="none")

        row = tk.Frame(self.frame, bg=_BG)
        row.pack(fill="x")
        tk.Label(row, text="detector", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(
            side="left"
        )
        kind_combo = ttk.Combobox(row, textvariable=self.kind_var,
                                   values=["none", "hsv", "dino", "trained", "yolo", "v2"],
                                   state="readonly", width=8)
        kind_combo.pack(side="left", padx=(4, 0))
        kind_combo.bind("<<ComboboxSelected>>", lambda _e: self._show_fields())

        self.hsv_lower_var = tk.StringVar(value="8 85 95")
        self.hsv_upper_var = tk.StringVar(value="25 250 245")
        self.close_kernel_var = tk.StringVar(value="0")
        self.min_circularity_var = tk.StringVar(value="0.0")
        self._hsv_frame = self._build_hsv_fields()

        self.centroids_var = tk.StringVar(
            value=str(labels_path(stage, "dino_centroids.npz")))
        self.score_threshold_var = tk.StringVar(value=str(DEFAULT_SCORE_THRESHOLD))
        self.region_threshold_var = tk.StringVar(value=str(DEFAULT_REGION_THRESHOLD))
        self._dino_frame = self._build_dino_fields()

        self.head_path_var = tk.StringVar(value=str(default_model("head", stage)))
        self.head_score_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_SCORE_THRESHOLD))
        self.head_region_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_REGION_THRESHOLD))
        self.head_size_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_SIZE_THRESHOLD))
        self._trained_frame = self._build_trained_fields()

        self.yolo_weights_var = tk.StringVar(value=str(default_model("yolo", stage)))
        self.yolo_conf_threshold_var = tk.StringVar(value=str(YOLO_DEFAULT_CONF_THRESHOLD))
        # perception_v2: admission floors are DERIVED
        # (scripts/perception/derive.py, 2026-08-25) - absolute patch mass
        # separates ring-present from ring-absent better than any other
        # available statistic, and the two classes need different values
        # because their distributions differ sharply.
        #
        # **A floor is only valid for the `patch_min_score` it was derived
        # at**, because the floor is a threshold on mass and the mass itself
        # is a sum over cells above that score. These are the p=0.98 pair;
        # the 0.84/0.44 that stood here until 2026-08-26 were derived
        # PRE-derivation against a different score, and that exact pairing
        # was measured to collapse `current` hit rate 86.9% -> 45.2%. The
        # emitted cache corroborates the pair in its own directory name:
        # `density_lb050_p098_pk050_cur020_nex040`.
        self.v2_min_cur_var = tk.StringVar(value="0.20")
        self.v2_min_nxt_var = tk.StringVar(value="0.40")
        self.v2_label_bonus_var = tk.StringVar(value="0.05")
        # Independently selectable halves of a v2 detector, remembered per
        # panel role (`prefs_key`) so `decision` and `showcase` keep their
        # own - the whole use of the feature is holding two generations at
        # once and flipping between them.
        stored = (load_prefs().get(_PREFS_ROOT, {}).get(prefs_key, {})
                  if prefs_key else {})
        self.v2_yolo_var = tk.StringVar(
            value=str(stored.get("yolo_ref") or default_yolo_ref(stage)))
        self.v2_heads_var = tk.StringVar(
            value=str(stored.get("heads_ref") or default_heads_ref(stage)))
        self._yolo_frame = self._build_yolo_fields()
        self._v2_frame = self._build_v2_fields()

        if stored.get("kind"):
            self.kind_var.set(str(stored["kind"]))
        self._show_fields()

    def remember(self) -> None:
        """Persist this panel's model selection under its role.

        Called when a config is actually APPLIED, not on every keystroke -
        a half-typed ref must not become next session's detector. Only the
        selection is stored, not the thresholds: the floors are derived
        values with a measured pairing behind them (see `v2_select_params`),
        and a remembered override of those is how a stale threshold outlives
        the session that justified it."""
        if not self.prefs_key:
            return
        root = dict(load_prefs().get(_PREFS_ROOT, {}))
        root[self.prefs_key] = {"kind": self.kind_var.get(),
                                "yolo_ref": ref_of_label(self.v2_yolo_var.get()),
                                "heads_ref": ref_of_label(self.v2_heads_var.get())}
        save_prefs({_PREFS_ROOT: root})

    def _entry(self, parent, var) -> tk.Entry:
        return tk.Entry(parent, textvariable=var, width=8, bg="#1a1a22", fg=_FG,
                         insertbackground=_FG)

    def _build_hsv_fields(self) -> tk.Frame:
        f = tk.Frame(self.frame, bg=_BG)
        for label, var, width in [
            ("lower (H S V)", self.hsv_lower_var, 12), ("upper (H S V)", self.hsv_upper_var, 12),
            ("close px", self.close_kernel_var, 5), ("min circ.", self.min_circularity_var, 5),
        ]:
            row = tk.Frame(f, bg=_BG)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=label, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                     anchor="w").pack(side="left")
            tk.Entry(row, textvariable=var, width=width, bg="#1a1a22", fg=_FG,
                      insertbackground=_FG).pack(side="left")
        return f

    def _build_dino_fields(self) -> tk.Frame:
        f = tk.Frame(self.frame, bg=_BG)
        row = tk.Frame(f, bg=_BG)
        row.pack(fill="x", pady=1)
        tk.Label(row, text="centroids", font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                 anchor="w").pack(side="left")
        tk.Entry(row, textvariable=self.centroids_var, width=28, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left")
        tk.Button(row, text="...", command=self._browse_centroids, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(2, 0))
        for label, var in [("score th.", self.score_threshold_var),
                            ("region th.", self.region_threshold_var)]:
            r = tk.Frame(f, bg=_BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                     anchor="w").pack(side="left")
            tk.Entry(r, textvariable=var, width=8, bg="#1a1a22", fg=_FG,
                      insertbackground=_FG).pack(side="left")
        return f

    def _build_trained_fields(self) -> tk.Frame:
        f = tk.Frame(self.frame, bg=_BG)
        row = tk.Frame(f, bg=_BG)
        row.pack(fill="x", pady=1)
        tk.Label(row, text="head", font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                 anchor="w").pack(side="left")
        tk.Entry(row, textvariable=self.head_path_var, width=28, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left")
        tk.Button(row, text="...", command=self._browse_head, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(2, 0))
        for label, var in [("score th.", self.head_score_threshold_var),
                            ("region th.", self.head_region_threshold_var),
                            ("size th.", self.head_size_threshold_var)]:
            r = tk.Frame(f, bg=_BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                     anchor="w").pack(side="left")
            tk.Entry(r, textvariable=var, width=8, bg="#1a1a22", fg=_FG,
                      insertbackground=_FG).pack(side="left")
        return f

    def _build_yolo_fields(self) -> tk.Frame:
        f = tk.Frame(self.frame, bg=_BG)
        row = tk.Frame(f, bg=_BG)
        row.pack(fill="x", pady=1)
        tk.Label(row, text="weights", font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                 anchor="w").pack(side="left")
        tk.Entry(row, textvariable=self.yolo_weights_var, width=28, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left")
        tk.Button(row, text="...", command=self._browse_yolo_weights, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(2, 0))
        r = tk.Frame(f, bg=_BG)
        r.pack(fill="x", pady=1)
        tk.Label(r, text="conf th.", font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=13,
                 anchor="w").pack(side="left")
        tk.Entry(r, textvariable=self.yolo_conf_threshold_var, width=8, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left")
        return f

    def _build_v2_fields(self) -> tk.Frame:
        f = tk.Frame(self.frame, bg=_BG)
        tk.Label(f, text="yolo + both heads, one decision per class",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG,
                 anchor="w").pack(fill="x")

        # The two halves are SEPARATE selections, never one "generation"
        # dropdown: they are trained by different scripts, and a mixed
        # pairing (new yolo, old heads) is what isolates which half of a
        # retrain actually moved - which is the open question about the
        # lab2 generation, measured flat at 38.9% -> 38.1% over 4115 frames.
        notes = {}
        for label, var, values in (
                ("yolo", self.v2_yolo_var,
                 [w.label for w in discover_yolo(self.stage)]),
                ("heads", self.v2_heads_var,
                 [w.label for w in discover_head_sets(self.stage)])):
            r = tk.Frame(f, bg=_BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                     width=13, anchor="w").pack(side="left")
            # editable, not readonly: a ref for a checkpoint that is not on
            # disk yet (a training run's `--out`) still has to be typeable
            combo = ttk.Combobox(f, textvariable=var, values=values, width=34)
            combo.pack(fill="x")
            combo.bind("<<ComboboxSelected>>", lambda _e: self._render_v2_notes())
            note = tk.Label(f, text="", font=("monospace", 7), fg=_FG_DIM, bg=_BG,
                            anchor="w", wraplength=240, justify="left")
            note.pack(fill="x")
            notes[label] = note
        self._v2_yolo_note, self._v2_heads_note = notes["yolo"], notes["heads"]

        for label, var in (("min mass cur", self.v2_min_cur_var),
                           ("min mass nxt", self.v2_min_nxt_var),
                           ("label bonus", self.v2_label_bonus_var)):
            r = tk.Frame(f, bg=_BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                     width=13, anchor="w").pack(side="left")
            tk.Entry(r, textvariable=var, width=8, bg="#1a1a22", fg=_FG,
                     insertbackground=_FG).pack(side="left")
        self._render_v2_notes()
        return f

    def _render_v2_notes(self) -> None:
        """Name the checkpoints actually in force, md5 included.

        A setting that changes behaviour and is not visible on screen drifts
        silently and invalidates the comparison it was set up for. These
        fingerprints are the same 8 hex chars an emitted cache records in its
        `meta.json` lineage, so "is the showcase running what produced this
        detection set" is answerable by reading two lines."""
        for var, widget in ((self.v2_yolo_var, self._v2_yolo_note),
                            (self.v2_heads_var, self._v2_heads_note)):
            found = resolve_weights(ref_of_label(var.get()), self.stage)
            widget.configure(text=found.describe(),
                             fg=_FG_DIM if found.exists else _FAIL)

    def _browse_centroids(self) -> None:
        path = filedialog.askopenfilename(initialdir=str(stage_dir("labels", self.stage)),
                                          filetypes=[("npz", "*.npz")])
        if path:
            self.centroids_var.set(path)

    def _browse_head(self) -> None:
        path = filedialog.askopenfilename(initialdir=str(kind_dir("head", self.stage)),
                                          filetypes=[("pt", "*.pt")])
        if path:
            self.head_path_var.set(path)

    def _browse_yolo_weights(self) -> None:
        path = filedialog.askopenfilename(initialdir=str(kind_dir("yolo", self.stage)),
                                          filetypes=[("pt", "*.pt")])
        if path:
            self.yolo_weights_var.set(path)

    def _show_fields(self) -> None:
        self._hsv_frame.pack_forget()
        self._dino_frame.pack_forget()
        self._trained_frame.pack_forget()
        self._yolo_frame.pack_forget()
        self._v2_frame.pack_forget()
        kind = self.kind_var.get()
        if kind == "hsv":
            self._hsv_frame.pack(fill="x", pady=(4, 0))
        elif kind == "dino":
            self._dino_frame.pack(fill="x", pady=(4, 0))
        elif kind == "trained":
            self._trained_frame.pack(fill="x", pady=(4, 0))
        elif kind == "yolo":
            self._yolo_frame.pack(fill="x", pady=(4, 0))
        elif kind == "v2":
            self._v2_frame.pack(fill="x", pady=(4, 0))
        # the just-(re)packed frame's widgets can otherwise sit unpainted -
        # solid black - until something else forces a redraw (2026-08-23,
        # see tk_utils.repaint_now's docstring)
        repaint_now(self.frame)

    def get_config(self) -> dict:
        """Main-thread only - reads Tk StringVars. Raises ValueError with a
        UI-presentable message on bad numeric input, rather than letting a
        raw ValueError from int()/float() surface uncaught."""
        kind = self.kind_var.get()
        if kind == "none":
            return {"kind": "none"}
        if kind == "hsv":
            try:
                lower = tuple(int(x) for x in self.hsv_lower_var.get().split())
                upper = tuple(int(x) for x in self.hsv_upper_var.get().split())
                if len(lower) != 3 or len(upper) != 3:
                    raise ValueError
            except ValueError:
                raise ValueError("HSV lower/upper must be 3 space-separated integers") from None
            try:
                close_kernel_px = int(self.close_kernel_var.get())
                min_circularity = float(self.min_circularity_var.get())
            except ValueError:
                raise ValueError("close px must be an integer, min circ. a number") from None
            return {"kind": "hsv", "hsv_lower": lower, "hsv_upper": upper,
                     "close_kernel_px": close_kernel_px, "min_circularity": min_circularity}
        if kind == "dino":
            centroids_path = Path(self.centroids_var.get().strip())
            if not centroids_path.exists():
                raise ValueError(f"centroids file not found: {centroids_path}")
            try:
                score_threshold = float(self.score_threshold_var.get())
                region_threshold = float(self.region_threshold_var.get())
            except ValueError:
                raise ValueError("score/region threshold must be numbers") from None
            return {"kind": "dino", "centroids_path": centroids_path,
                     "score_threshold": score_threshold, "region_threshold": region_threshold}
        if kind == "trained":
            head_path = Path(self.head_path_var.get().strip())
            if not head_path.exists():
                raise ValueError(f"head file not found: {head_path}")
            try:
                score_threshold = float(self.head_score_threshold_var.get())
                region_threshold = float(self.head_region_threshold_var.get())
                size_threshold = float(self.head_size_threshold_var.get())
            except ValueError:
                raise ValueError("score/region/size threshold must be numbers") from None
            return {"kind": "trained", "head_path": head_path,
                     "score_threshold": score_threshold, "region_threshold": region_threshold,
                     "size_threshold": size_threshold}
        if kind == "yolo":
            weights_path = Path(self.yolo_weights_var.get().strip())
            if not weights_path.exists():
                raise ValueError(f"weights file not found: {weights_path}")
            try:
                conf_threshold = float(self.yolo_conf_threshold_var.get())
            except ValueError:
                raise ValueError("conf threshold must be a number") from None
            return {"kind": "yolo", "weights_path": weights_path,
                     "conf_threshold": conf_threshold}
        if kind == "v2":
            try:
                cur = float(self.v2_min_cur_var.get())
                nxt = float(self.v2_min_nxt_var.get())
                bonus = float(self.v2_label_bonus_var.get())
            except ValueError:
                raise ValueError("v2 admission floors / label bonus must be "
                                 "numbers") from None
            # Validated here rather than at load time so the message names
            # the missing file - a torch load failure four frames later says
            # only that something went wrong in a worker thread.
            yolo = resolve_weights(ref_of_label(self.v2_yolo_var.get()), self.stage)
            heads = resolve_weights(ref_of_label(self.v2_heads_var.get()), self.stage)
            for found, what in ((yolo, "yolo weights"), (heads, "head set")):
                if not found.exists:
                    raise ValueError(f"{what}: {found.describe()}")
            return {"kind": "v2", "stage": self.stage,
                    "min_mass": (("current", cur), ("next", nxt)),
                    "label_bonus": bonus, "mass": "density",
                    "yolo_ref": yolo.ref, "heads_ref": heads.ref,
                    # the fingerprints travel WITH the config, so whatever
                    # displays this selection is naming the bytes that were
                    # actually resolved rather than re-deriving them later
                    # against a file that may since have been retrained
                    "yolo_fingerprint": yolo.fingerprint(),
                    "heads_fingerprint": heads.fingerprint()}
        raise ValueError(f"unknown detector kind: {kind!r}")
