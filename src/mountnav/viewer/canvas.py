"""Shared frame-display + overlay-drawing Tk widget.

Extracted 2026-08-17 from the near-duplicated "fit image to canvas, track
scale/offset, map click -> image coords, draw overlays" logic that had
grown independently in scripts/label_frames.py and scripts/view_episode.py
(the type checker had already flagged it as a repeated fragment) - both
the random-batch labeler and the manual timeline mode need exactly this,
so it's one widget now, not two copies that can drift out of sync.
"""
from __future__ import annotations

import math
import tkinter as tk

import numpy as np
from PIL import Image, ImageTk

from mountnav.viewer.label_colors import (
    COHERENCE_COLORS, SUGGESTION_DASH, detector_class_color, dim, short_class)
from mountnav.viewer.rich_detections import score_alpha

_MARK = "#ff4040"
_PREVIEW = "#39ff6a"
_PRED_COLOR = "#ff9040"
_GT_COLOR = "#39ff6a"
_FG_DIM_SUGGEST = "#7a7a88"   # unclassed suggestion, when no class colour applies
# 25% stipple: a solid fill would hide the ring the box describes, and
# re-checking the extent call is the reason to look at a labelled frame
_TINT_STIPPLE = "gray25"
_CMP_MAX_R = 90       # px - comparison-arrow max length, clamped regardless of magnitude
_DOT_R = 4            # px - policy decision-input dot radius
_CMP_PX_PER_DEGS = 2.0  # px per deg/s - a visual aid, not a calibrated mapping


def to_uv(px: float, py: float, w: int, h: int) -> tuple[float, float]:
    return (px - w / 2) / (w / 2), (py - h / 2) / (h / 2)


def _alpha_to_stipple(alpha: float) -> str:
    """Tk canvas fills have no real alpha channel - approximates one with
    stock stipple bitmaps (bundled with Tk, no external file needed).
    Coarse (3 buckets) but sufficient for "eyeball the score field's
    shape," this round's stated goal."""
    if alpha < 0.35:
        return "gray25"
    if alpha < 0.7:
        return "gray50"
    return "gray75"


class FrameCanvas:
    """Wraps a `tk.Canvas`. Owns exactly one displayed frame plus two
    optional overlays (a detector prediction circle, a ground-truth box)
    and the two-click bbox interaction state - callers drive it through
    this API rather than touching `.canvas` directly, so the scale/offset
    bookkeeping only ever lives in one place."""

    def __init__(self, parent, bg: str = "black", width: int = 960, height: int = 540) -> None:
        # explicit width/height give the canvas a sane natural (requested)
        # size for Tk's geometry propagation to size the window around
        # (ViewerApp._fit_to_content) - `pack(fill="both", expand=True)`
        # still lets it grow/shrink freely once the window is resized, the
        # letterbox math in _redraw() handles any actual size.
        self.canvas = tk.Canvas(parent, bg=bg, highlightthickness=0, width=width, height=height)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())

        self._image: np.ndarray | None = None
        self._photo = None
        self._scale = 1.0
        self._offset = (0, 0)
        self._fast = False

        self._img_id: int | None = None
        self._pred_id: int | None = None
        self._marker_id: int | None = None
        self._preview_id: int | None = None

        self._pred: tuple[tuple[float, float], float] | None = None  # (uv, target_scale)
        self._gt_boxes: list[dict] = []
        self._pending_corner: tuple[float, float] | None = None  # image-pixel coords
        self._pending_tag: str | None = None    # which class opened it (see bind_right_click)
        self._comparison_arrows: list[tuple[str, float, float, str]] = []  # (label, dyaw, dpitch, color)
        self._decision_dots: list[dict] = []
        self._suggestion_boxes: list[dict] = []
        self._rich_entries: list[dict] = []  # round 2: raw multi-detection display entries

    # -- placement / events -------------------------------------------------

    def grid(self, **kw) -> None:
        self.canvas.grid(**kw)

    def pack(self, **kw) -> None:
        self.canvas.pack(**kw)

    def bind_click(self, handler) -> None:
        self.canvas.bind("<Button-1>", handler)

    def bind_right_click(self, handler) -> None:
        """Right mouse button. The labeler uses LMB/RMB to mean *which ring
        class* is being drawn (docs/LABELING.md), so the class comes from
        the gesture rather than from a mode the user has to remember."""
        self.canvas.bind("<Button-3>", handler)

    def bind_motion(self, handler) -> None:
        self.canvas.bind("<Motion>", handler)

    # -- content --------------------------------------------------------------

    def show_image(self, image: np.ndarray, fast: bool = False) -> None:
        """`fast=True` uses NEAREST resampling (~6x cheaper, measured in
        scripts/view_episode.py) - worth it during playback, not for a
        single still frame being labeled."""
        self._image = image
        self._fast = fast
        self._redraw()

    def set_pred(self, uv: tuple[float, float] | None, target_scale: float = 0.0) -> None:
        self._pred = (uv, target_scale) if uv is not None else None
        self._redraw_overlays()

    def set_comparison_arrows(self, arrows: list[tuple[str, float, float, str]]) -> None:
        """`arrows`: (label, dyaw_deg_s, dpitch_deg_s, color), drawn from
        screen center. Deliberately does NOT use the image-fit scale the
        way `set_pred`/`set_gt_bbox` do - these are angular RATES (deg/s),
        not screen positions, so they get their own fixed px-per-deg/s
        scale (`_CMP_PX_PER_DEGS`) clamped to a fixed max length
        (`_CMP_MAX_R`) regardless of how the frame itself is scaled."""
        self._comparison_arrows = arrows
        self._redraw_overlays()

    def set_decision_dots(self, dots: list[dict]) -> None:
        """`[{"uv": (u, v), "color": str}]` - the detections a policy
        comparison actually steered from.

        Screen positions, so unlike `set_comparison_arrows` these use the
        image-fit scale. Drawn as bare dots with no caption: they sit on top
        of whatever box overlays are already up, and any text here would
        collide with the confidence/class captions those already carry."""
        self._decision_dots = dots
        self._redraw_overlays()

    def set_rich_detections(self, entries: list[dict]) -> None:
        """Round 2's "eyeball everything" raw-detection overlay
        (docs/deprecated/planning/DONE_label_view_detections_tasks.md) - one entry per added
        detection-display pipeline:
        `{"mode": "boxes", "color": str, "boxes": [YoloBox, ...]}` or
        `{"mode": "patch-scores", "color": str, "score": ndarray,
        "gh": int, "gw": int, "threshold": float}`. Unlike
        `set_comparison_arrows`, these ARE screen positions, so they use
        the same image-fit scale/offset as `set_pred`/`set_gt_bbox`."""
        self._rich_entries = entries
        self._redraw_overlays()

    def set_suggestion_boxes(self, boxes: list[dict]) -> None:
        """Machine-proposed boxes awaiting a human's yes/no
        (`label_colors.suggestion_overlay`): `{"bbox", "outline", "label"}`.

        A separate overlay from `set_gt_boxes` rather than a flag on it, so
        a suggestion cannot inherit a committed label's solid outline by a
        forgotten keyword - the two are drawn by different code, dashed
        versus solid, and the difference cannot be lost in an edit."""
        self._suggestion_boxes = list(boxes)
        self._redraw_overlays()

    def set_gt_bbox(self, bbox: list[float] | None, color: str = _GT_COLOR) -> None:
        """Single, untinted box - convenience wrapper over `set_gt_boxes`."""
        self.set_gt_boxes([] if bbox is None
                          else [{"bbox": bbox, "outline": color, "left": None, "right": None}])

    def set_gt_boxes(self, boxes: list[dict]) -> None:
        """Ground-truth boxes for this frame. A list rather than one box
        since label schema v2 (2026-08-23): a frame can carry both a
        `current` and a `next` checkpoint.

        Each entry is `{"bbox": [u0, v0, u1, v1], "outline": color,
        "left": color | None, "right": color | None,
        "label": str}` - see
        `mountnav.viewer.label_colors.box_overlay`. `left`/`right` tint the
        box's two halves with the occlusion and traversability classes, so
        both axes are readable without opening the label file; either may be
        None (an unclassified box, or a `next` box, which has no
        traversability)."""
        self._gt_boxes = list(boxes)
        self._redraw_overlays()

    @property
    def image_size(self) -> tuple[int, int] | None:
        """(w, h) of the currently shown image, or None if nothing's shown."""
        if self._image is None:
            return None
        h, w = self._image.shape[:2]
        return w, h

    # -- click-to-bbox interaction ----------------------------------------

    def image_coords(self, event, allow_outside: bool = False) -> tuple[float, float] | None:
        """Event -> (px, py) in the original image's pixel space, or None
        if the click landed outside the displayed image (e.g. in the
        letterboxed margin).

        `allow_outside=True` returns the coordinate anyway, un-clamped and
        possibly negative or past the image size. That is what the labeler
        drags with: a ring leaving the frame edge has to be boxed by
        dragging past the boundary, and the resulting corner is pulled back
        to the edge by `boxes_geom.clamp_box` **in normalized space**, where
        the label is actually written. Deliberately not clamped to the image
        rect here - clamping in pixels would silently disagree with the
        stored number by a scale factor on a letterboxed canvas.
        """
        if self._image is None:
            return None
        ox, oy = self._offset
        px = (event.x - ox) / self._scale
        py = (event.y - oy) / self._scale
        h, w = self._image.shape[:2]
        if not allow_outside and not (0 <= px < w and 0 <= py < h):
            return None
        return px, py

    def _clamp_to_image(self, x: float, y: float) -> tuple[float, float]:
        """Widget coords pulled onto the displayed image rectangle.

        Display only: the drawn rubber band has to agree with the box that
        will be stored, and the image rect corresponds exactly to normalized
        [-1, 1], so clamping here and clamping with `clamp_box` land in the
        same place. `clamp_box` remains the authority - this only keeps the
        preview from drawing a box the save would not produce."""
        if self._image is None:
            return x, y
        h, w = self._image.shape[:2]
        ox, oy = self._offset
        x0, y0 = ox, oy
        x1, y1 = ox + w * self._scale, oy + h * self._scale
        return min(x1, max(x0, x)), min(y1, max(y0, y))

    @property
    def has_pending_corner(self) -> bool:
        return self._pending_corner is not None

    @property
    def pending_tag(self) -> str | None:
        """What `start_pending_corner` was given - the labeler reads this to
        detect a box started with one button and finished with the other."""
        return self._pending_tag

    def start_pending_corner(self, event, px: float, py: float, tag: str | None = None,
                              color: str = _MARK) -> None:
        """`tag` records what opened this box (the labeler stores the ring
        class); `color` tints the marker and preview so the class in flight
        is visible before the box is finished."""
        self._pending_corner = (px, py)
        self._pending_tag = tag
        self._pending_color = color
        r = 4
        # drawn where the corner will actually LAND, not where the pointer
        # was - a first click in the letterbox margin clamps to the edge
        mx, my = self._clamp_to_image(event.x, event.y)
        self._marker_id = self.canvas.create_oval(
            mx - r, my - r, mx + r, my + r, outline=color, width=2)

    def update_preview(self, event) -> None:
        if self._pending_corner is None:
            return
        ox, oy = self._offset
        x0c, y0c = self._clamp_to_image(
            self._pending_corner[0] * self._scale + ox,
            self._pending_corner[1] * self._scale + oy)
        # the rubber band stops at the frame edge because the saved box will
        # too (`boxes_geom.clamp_box`) - dragging on past it and watching the
        # outline keep going would promise a box that is never written
        x1c, y1c = self._clamp_to_image(event.x, event.y)
        if self._preview_id is None:
            self._preview_id = self.canvas.create_rectangle(
                x0c, y0c, x1c, y1c,
                outline=getattr(self, "_pending_color", _PREVIEW), width=2)
        else:
            self.canvas.coords(self._preview_id, x0c, y0c, x1c, y1c)

    def pop_pending_corner(self) -> tuple[float, float] | None:
        """Clears and returns the pending first-click corner (image-pixel
        coords), so the caller can finish building a bbox from it plus the
        second click's coords."""
        corner = self._pending_corner
        self.clear_pending()
        return corner

    def clear_pending(self) -> None:
        if self._preview_id is not None:
            self.canvas.delete(self._preview_id)
            self._preview_id = None
        if self._marker_id is not None:
            self.canvas.delete(self._marker_id)
            self._marker_id = None
        self._pending_corner = None
        self._pending_tag = None

    # -- drawing --------------------------------------------------------------

    def _redraw(self) -> None:
        if self._image is None:
            return
        # An unmapped/not-yet-laid-out Tk canvas reports width 1, not 0, so
        # `winfo_width() or 800` never actually fired - the scale collapsed to
        # ~1/1920 instead, putting every click outside the image. Harmless in
        # the app (ViewerApp._fit_to_content forces a layout pass first) but it
        # made the fallback a lie, and headless drives unusable.
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        cw = cw if cw > 1 else 800
        ch = ch if ch > 1 else 600
        h, w = self._image.shape[:2]
        self._scale = min(cw / w, ch / h)
        disp_w, disp_h = max(1, int(w * self._scale)), max(1, int(h * self._scale))
        ox, oy = (cw - disp_w) // 2, (ch - disp_h) // 2
        self._offset = (ox, oy)

        resample = Image.NEAREST if self._fast else Image.BILINEAR
        pil = Image.fromarray(self._image).resize((disp_w, disp_h), resample)
        self._photo = ImageTk.PhotoImage(pil)
        if self._img_id is None:
            self._img_id = self.canvas.create_image(ox, oy, anchor="nw", image=self._photo)
        else:
            # itemconfig + coords instead of delete("all") + create_image:
            # avoids Tk tearing down and rebuilding the canvas item every
            # single frame during playback (measured cost in the original
            # scripts/view_episode.py).
            self.canvas.itemconfig(self._img_id, image=self._photo)
            self.canvas.coords(self._img_id, ox, oy)
        self._redraw_overlays()

    def _redraw_overlays(self) -> None:
        if self._image is None:
            return
        h, w = self._image.shape[:2]
        ox, oy = self._offset
        scale = self._scale

        if self._pred is not None:
            (u, v), target_scale = self._pred
            px, py = u * (w / 2) + w / 2, v * (h / 2) + h / 2
            r_px = math.exp(target_scale)
            cx, cy, r = px * scale + ox, py * scale + oy, r_px * scale
            coords = (cx - r, cy - r, cx + r, cy + r)
            if self._pred_id is None:
                self._pred_id = self.canvas.create_oval(*coords, outline=_PRED_COLOR, width=2)
            else:
                self.canvas.coords(self._pred_id, *coords)
                self.canvas.itemconfig(self._pred_id, state="normal")
        elif self._pred_id is not None:
            self.canvas.itemconfig(self._pred_id, state="hidden")

        # tag-based delete+recreate, like the comparison arrows below: the
        # number of ground-truth boxes per frame is now variable (schema v2)
        self.canvas.delete("gt_overlay")
        for entry in self._gt_boxes:
            u0, v0, u1, v1 = entry["bbox"]
            x0, y0 = u0 * (w / 2) + w / 2, v0 * (h / 2) + h / 2
            x1, y1 = u1 * (w / 2) + w / 2, v1 * (h / 2) + h / 2
            cx0, cy0 = x0 * scale + ox, y0 * scale + oy
            cx1, cy1 = x1 * scale + ox, y1 * scale + oy
            mid = (cx0 + cx1) / 2
            # half-tints first, outline last so the border stays crisp on top
            left, right = entry.get("left"), entry.get("right")
            if left is not None:
                # a `next` box has no traversability, so its occlusion tint
                # spans the whole box rather than leaving a blank half
                self.canvas.create_rectangle(
                    cx0, cy0, mid if right is not None else cx1, cy1,
                    fill=left, stipple=_TINT_STIPPLE, outline="", tags="gt_overlay")
            if right is not None:
                self.canvas.create_rectangle(
                    mid, cy0, cx1, cy1,
                    fill=right, stipple=_TINT_STIPPLE, outline="", tags="gt_overlay")
            outline = entry.get("outline", _GT_COLOR)
            self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=outline, width=2,
                                          tags="gt_overlay")
            caption = entry.get("label")
            if caption:
                # above the box, but flipped inside when the box is near the
                # top of the frame - rings sit high on screen constantly
                # while climbing, and a caption drawn off-canvas is just gone
                above = cy0 - oy > 12
                self.canvas.create_text(
                    cx0 + 2, cy0 - 2 if above else cy0 + 2, text=caption,
                    anchor="sw" if above else "nw", fill=outline,
                    font=("monospace", 8), tags="gt_overlay")

        # machine suggestions: dashed, dimmed, `?`-captioned, and drawn AFTER
        # the ground truth so an accepted suggestion's solid box sits under
        # nothing - the frame must read as "labelled" the instant it is.
        self.canvas.delete("suggest_overlay")
        for entry in self._suggestion_boxes:
            u0, v0, u1, v1 = entry["bbox"]
            cx0 = (u0 * (w / 2) + w / 2) * scale + ox
            cy0 = (v0 * (h / 2) + h / 2) * scale + oy
            cx1 = (u1 * (w / 2) + w / 2) * scale + ox
            cy1 = (v1 * (h / 2) + h / 2) * scale + oy
            outline = entry.get("outline", _FG_DIM_SUGGEST)
            self.canvas.create_rectangle(cx0, cy0, cx1, cy1, outline=outline, width=2,
                                          dash=SUGGESTION_DASH, tags="suggest_overlay")
            caption = entry.get("label")
            if caption:
                above = cy0 - oy > 12
                self.canvas.create_text(
                    cx0 + 2, cy0 - 2 if above else cy0 + 2, text=caption,
                    anchor="sw" if above else "nw", fill=outline,
                    font=("monospace", 8), tags="suggest_overlay")

        # tag-based delete+recreate (not itemconfig/coords like the image
        # and the other two overlays above) - the number of arrows changes
        # dynamically as comparisons are added/removed, and there are at
        # most a handful of them, so the per-frame cost this adds is
        # negligible next to redrawing the actual video frame.
        self.canvas.delete("cmp_overlay")
        if self._comparison_arrows:
            cx, cy = w / 2 * scale + ox, h / 2 * scale + oy
            for i, (label, dyaw, dpitch, color) in enumerate(self._comparison_arrows):
                dx = max(-_CMP_MAX_R, min(_CMP_MAX_R, dyaw * _CMP_PX_PER_DEGS))
                dy = max(-_CMP_MAX_R, min(_CMP_MAX_R, dpitch * _CMP_PX_PER_DEGS))
                self.canvas.create_line(cx, cy, cx + dx, cy + dy, fill=color, width=3,
                                         arrow="last", tags="cmp_overlay")
                self.canvas.create_text(cx + 10, cy + 16 + i * 14, text=label, anchor="w",
                                         fill=color, font=("monospace", 9, "bold"),
                                         tags="cmp_overlay")

        # policy decision inputs. Drawn after the arrows and before the raw
        # detections so a dot is never hidden under a box outline.
        self.canvas.delete("decision_overlay")
        for dot in self._decision_dots:
            u, v = dot["uv"]
            dx = (u * (w / 2) + w / 2) * scale + ox
            dy = (v * (h / 2) + h / 2) * scale + oy
            self.canvas.create_oval(dx - _DOT_R, dy - _DOT_R, dx + _DOT_R, dy + _DOT_R,
                                     fill=dot["color"], outline="",
                                     tags="decision_overlay")

        # round 2 (docs/deprecated/planning/DONE_label_view_detections_tasks.md): raw, un-fused
        # multi-detection display. Same tag-based delete+recreate as the
        # comparison arrows above, for the same reason (dynamic entry
        # count) - a "patch-scores" entry can be a few hundred cells, so
        # this is real per-redraw cost, acceptable for an eyeballing tool
        # scrubbing/paused on one frame, noticeably heavier during Play
        # with several such entries active at once.
        self.canvas.delete("rich_overlay")
        for entry in self._rich_entries:
            color = entry["color"]
            if entry["mode"] == "rings":
                # The ring the decision settled on, at the chosen box's own
                # radius. A separate entry from "boxes" so the two toggle
                # independently: a rectangle says where a detector put a box,
                # the ring says what is being aimed at, and wanting one
                # without the other is the normal case.
                for box in entry["rings"]:
                    bx0 = (box.u - box.w_norm / 2) * (w / 2) + w / 2
                    by0 = (box.v - box.h_norm / 2) * (h / 2) + h / 2
                    bx1 = (box.u + box.w_norm / 2) * (w / 2) + w / 2
                    by1 = (box.v + box.h_norm / 2) * (h / 2) + h / 2
                    c = (bx0 * scale + ox, by0 * scale + oy,
                         bx1 * scale + ox, by1 * scale + oy)
                    cmap = entry.get("class_colors") or {}
                    ring_color = cmap.get(box.cls.replace("ring_", "")) or \
                        detector_class_color(box.cls, color)
                    self.canvas.create_oval(*c, outline=ring_color, width=3,
                                            tags="rich_overlay")
                continue
            if entry["mode"] == "boxes":
                for box in entry["boxes"]:
                    bx0 = (box.u - box.w_norm / 2) * (w / 2) + w / 2
                    by0 = (box.v - box.h_norm / 2) * (h / 2) + h / 2
                    bx1 = (box.u + box.w_norm / 2) * (w / 2) + w / 2
                    by1 = (box.v + box.h_norm / 2) * (h / 2) + h / 2
                    coords = (bx0 * scale + ox, by0 * scale + oy, bx1 * scale + ox, by1 * scale + oy)
                    line_width = max(1, min(4, round(1 + box.conf * 3)))
                    # Colour precedence: coherence role, then convergence,
                    # then class. Class decides the colour when the weights
                    # are multi-class, so a prediction and the ground truth of
                    # the same class read as the same thing; the pipeline's
                    # own colour is the fallback for single-class weights.
                    # A role outranks that, because on a frame with several
                    # `current` candidates "which one is actually steered at"
                    # is the more urgent question than "what class is this".
                    role = getattr(box, "role", "")
                    converged = getattr(box, "conf_other", None) is not None
                    cmap = entry.get("class_colors")
                    if cmap:
                        # Hue = class, contrast = chosen or not. One showcase
                        # always draws two classes, so a single hue would make
                        # "which ring is this" unanswerable - which is the
                        # question the two-class split exists for.
                        base = cmap.get(box.cls.replace("ring_", ""), color)
                        box_color = base if role == "selected" else dim(base)
                        if role == "selected":
                            line_width = max(line_width, 3)
                    elif role == "selected":
                        box_color = COHERENCE_COLORS["selected"]
                        line_width = max(line_width, 3)
                    elif converged:
                        box_color = COHERENCE_COLORS["converged"]
                    else:
                        box_color = detector_class_color(box.cls, color)
                    if role == "suppressed" and not entry.get("class_colors"):
                        # a current that lost the arbitration: kept on screen,
                        # dimmed, so a wrong pick is visible rather than
                        # silently absent
                        box_color = dim(box_color)
                    self.canvas.create_rectangle(*coords, outline=box_color,
                                                  width=line_width, tags="rich_overlay")
                    if converged:
                        # one ring the detector named twice - both numbers, so
                        # the merge is judgeable instead of just asserted
                        caption = f"conv {box.conf:.2f} {box.conf_other:.2f}"
                    else:
                        caption = (f"{short_class(box.cls)} {box.conf:.2f}" if box.cls
                                   else f"{box.conf:.2f}")
                    above = coords[1] - oy > 12
                    self.canvas.create_text(
                        coords[0] + 2, coords[1] - 2 if above else coords[1] + 2, text=caption,
                        anchor="sw" if above else "nw", fill=box_color,
                        font=("monospace", 8), tags="rich_overlay")
            else:  # "patch-scores"
                score, gh, gw = entry["score"], entry["gh"], entry["gw"]
                threshold = entry["threshold"]
                cell_w_img, cell_h_img = w / gw, h / gh
                for idx in range(gh * gw):
                    alpha = score_alpha(float(score[idx]), threshold)
                    if alpha <= 0.0:
                        continue
                    gy, gx = divmod(idx, gw)
                    x0 = gx * cell_w_img * scale + ox
                    y0 = gy * cell_h_img * scale + oy
                    x1 = (gx + 1) * cell_w_img * scale + ox
                    y1 = (gy + 1) * cell_h_img * scale + oy
                    self.canvas.create_rectangle(
                        x0, y0, x1, y1, fill=color, outline="",
                        stipple=_alpha_to_stipple(alpha), tags="rich_overlay")
