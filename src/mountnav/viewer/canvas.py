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

_MARK = "#ff4040"
_PREVIEW = "#39ff6a"
_PRED_COLOR = "#ff9040"
_GT_COLOR = "#39ff6a"


def to_uv(px: float, py: float, w: int, h: int) -> tuple[float, float]:
    return (px - w / 2) / (w / 2), (py - h / 2) / (h / 2)


class FrameCanvas:
    """Wraps a `tk.Canvas`. Owns exactly one displayed frame plus two
    optional overlays (a detector prediction circle, a ground-truth box)
    and the two-click bbox interaction state - callers drive it through
    this API rather than touching `.canvas` directly, so the scale/offset
    bookkeeping only ever lives in one place."""

    def __init__(self, parent, bg: str = "black") -> None:
        self.canvas = tk.Canvas(parent, bg=bg, highlightthickness=0)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())

        self._image: np.ndarray | None = None
        self._photo = None
        self._scale = 1.0
        self._offset = (0, 0)
        self._fast = False

        self._img_id: int | None = None
        self._pred_id: int | None = None
        self._gt_id: int | None = None
        self._marker_id: int | None = None
        self._preview_id: int | None = None

        self._pred: tuple[tuple[float, float], float] | None = None  # (uv, target_scale)
        self._gt_bbox: list[float] | None = None
        self._gt_color: str = _GT_COLOR
        self._pending_corner: tuple[float, float] | None = None  # image-pixel coords

    # -- placement / events -------------------------------------------------

    def grid(self, **kw) -> None:
        self.canvas.grid(**kw)

    def pack(self, **kw) -> None:
        self.canvas.pack(**kw)

    def bind_click(self, handler) -> None:
        self.canvas.bind("<Button-1>", handler)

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

    def set_gt_bbox(self, bbox: list[float] | None, color: str = _GT_COLOR) -> None:
        self._gt_bbox = bbox
        self._gt_color = color
        if self._gt_id is not None:
            self.canvas.itemconfig(self._gt_id, outline=color)
        self._redraw_overlays()

    @property
    def image_size(self) -> tuple[int, int] | None:
        """(w, h) of the currently shown image, or None if nothing's shown."""
        if self._image is None:
            return None
        h, w = self._image.shape[:2]
        return w, h

    # -- click-to-bbox interaction ----------------------------------------

    def image_coords(self, event) -> tuple[float, float] | None:
        """Event -> (px, py) in the original image's pixel space, or None
        if the click landed outside the displayed image (e.g. in the
        letterboxed margin)."""
        if self._image is None:
            return None
        ox, oy = self._offset
        px = (event.x - ox) / self._scale
        py = (event.y - oy) / self._scale
        h, w = self._image.shape[:2]
        if not (0 <= px < w and 0 <= py < h):
            return None
        return px, py

    @property
    def has_pending_corner(self) -> bool:
        return self._pending_corner is not None

    def start_pending_corner(self, event, px: float, py: float) -> None:
        self._pending_corner = (px, py)
        r = 4
        self._marker_id = self.canvas.create_oval(
            event.x - r, event.y - r, event.x + r, event.y + r, outline=_MARK, width=2)

    def update_preview(self, event) -> None:
        if self._pending_corner is None:
            return
        ox, oy = self._offset
        x0c = self._pending_corner[0] * self._scale + ox
        y0c = self._pending_corner[1] * self._scale + oy
        if self._preview_id is None:
            self._preview_id = self.canvas.create_rectangle(
                x0c, y0c, event.x, event.y, outline=_PREVIEW, width=2)
        else:
            self.canvas.coords(self._preview_id, x0c, y0c, event.x, event.y)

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

    # -- drawing --------------------------------------------------------------

    def _redraw(self) -> None:
        if self._image is None:
            return
        cw = self.canvas.winfo_width() or 800
        ch = self.canvas.winfo_height() or 600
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

        if self._gt_bbox is not None:
            u0, v0, u1, v1 = self._gt_bbox
            x0, y0 = u0 * (w / 2) + w / 2, v0 * (h / 2) + h / 2
            x1, y1 = u1 * (w / 2) + w / 2, v1 * (h / 2) + h / 2
            coords = (x0 * scale + ox, y0 * scale + oy, x1 * scale + ox, y1 * scale + oy)
            if self._gt_id is None:
                self._gt_id = self.canvas.create_rectangle(*coords, outline=self._gt_color, width=2)
            else:
                self.canvas.coords(self._gt_id, *coords)
                self.canvas.itemconfig(self._gt_id, state="normal")
        elif self._gt_id is not None:
            self.canvas.itemconfig(self._gt_id, state="hidden")
