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
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from mountnav.perception.base import Detector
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

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"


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
    raise ValueError(f"unknown detector kind: {kind!r}")


class DetectorConfigPanel:
    def __init__(self, parent) -> None:
        self.frame = tk.Frame(parent, bg=_BG)
        self.kind_var = tk.StringVar(value="none")

        row = tk.Frame(self.frame, bg=_BG)
        row.pack(fill="x")
        tk.Label(row, text="detector", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(
            side="left"
        )
        kind_combo = ttk.Combobox(row, textvariable=self.kind_var,
                                   values=["none", "hsv", "dino", "trained", "yolo"],
                                   state="readonly", width=8)
        kind_combo.pack(side="left", padx=(4, 0))
        kind_combo.bind("<<ComboboxSelected>>", lambda _e: self._show_fields())

        self.hsv_lower_var = tk.StringVar(value="8 85 95")
        self.hsv_upper_var = tk.StringVar(value="25 250 245")
        self.close_kernel_var = tk.StringVar(value="0")
        self.min_circularity_var = tk.StringVar(value="0.0")
        self._hsv_frame = self._build_hsv_fields()

        self.centroids_var = tk.StringVar(value="data/labels/dino_centroids.npz")
        self.score_threshold_var = tk.StringVar(value=str(DEFAULT_SCORE_THRESHOLD))
        self.region_threshold_var = tk.StringVar(value=str(DEFAULT_REGION_THRESHOLD))
        self._dino_frame = self._build_dino_fields()

        self.head_path_var = tk.StringVar(value=DEFAULT_HEAD_PATH)
        self.head_score_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_SCORE_THRESHOLD))
        self.head_region_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_REGION_THRESHOLD))
        self.head_size_threshold_var = tk.StringVar(value=str(HEAD_DEFAULT_SIZE_THRESHOLD))
        self._trained_frame = self._build_trained_fields()

        self.yolo_weights_var = tk.StringVar(value="data/models/yolo_nano_full.pt")
        self.yolo_conf_threshold_var = tk.StringVar(value=str(YOLO_DEFAULT_CONF_THRESHOLD))
        self._yolo_frame = self._build_yolo_fields()

        self._show_fields()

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

    def _browse_centroids(self) -> None:
        path = filedialog.askopenfilename(initialdir="data/labels", filetypes=[("npz", "*.npz")])
        if path:
            self.centroids_var.set(path)

    def _browse_head(self) -> None:
        path = filedialog.askopenfilename(initialdir="data/models", filetypes=[("pt", "*.pt")])
        if path:
            self.head_path_var.set(path)

    def _browse_yolo_weights(self) -> None:
        path = filedialog.askopenfilename(initialdir="data/models", filetypes=[("pt", "*.pt")])
        if path:
            self.yolo_weights_var.set(path)

    def _show_fields(self) -> None:
        self._hsv_frame.pack_forget()
        self._dino_frame.pack_forget()
        self._trained_frame.pack_forget()
        self._yolo_frame.pack_forget()
        kind = self.kind_var.get()
        if kind == "hsv":
            self._hsv_frame.pack(fill="x", pady=(4, 0))
        elif kind == "dino":
            self._dino_frame.pack(fill="x", pady=(4, 0))
        elif kind == "trained":
            self._trained_frame.pack(fill="x", pady=(4, 0))
        elif kind == "yolo":
            self._yolo_frame.pack(fill="x", pady=(4, 0))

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
        raise ValueError(f"unknown detector kind: {kind!r}")
