#!/usr/bin/env python3
"""Quick manual ring bounding-box labeling tool.

Ring-center error (PROJECT.md §5.3 offline scoring) needs ground-truth ring
position, and nothing in the project produces that yet - no sanctioned API
gives ring world/screen position, and full geometric reprojection is a dead
end anyway (altitude and camera pitch are both already-documented lost
telemetry, PROJECT.md §3.1). Manual annotation of a small sample is the
practical path: pool frames from one or more recorded episodes, sample N at
random, mark a bounding box around the ring (or "no ring visible") on each.
Labels save incrementally, so an interrupted session loses nothing.

Bounding box, not a single center click: the ring is a large open loop, not
a solid disc - its interior is see-through (sky/terrain visible through the
hole), so a center-point click samples whatever's behind it, not the ring's
own gold/bronze rim material. A box lets color sampling exclude the hollow
middle and sample the rim band instead, and gives real ground truth for
apparent size (target_scale), not just position.

If the ring is partially occluded or cut off by the screen edge, box the
*full inferred extent* (best estimate of the whole ring, extrapolating the
hidden part) - not just the visible fragment. Rings are a fixed, known
shape, so this is a reasonable ask, and it's what NavTarget's position/size
actually mean: the true target, not "whatever fragment happened to be
unoccluded." If a frame is too obscured to reasonably guess, use `n`.

Usage:
.venv/bin/python scripts/label_frames.py --n 30 --out data/labels/ring_bboxes.json
    (no episode dirs given -> auto-discovers every episode under --episodes-root,
    default data/episodes/ - episodes that fail to load, e.g. schema-stale ones
    like old run1/run3/run4, are skipped with a warning, not fatal)

.venv/bin/python scripts/label_frames.py data/episodes/run5 data/episodes/run6 \\
    --n 30 --out data/labels/ring_bboxes.json
    (or name specific episode dirs explicitly instead)

Controls:
  click, click        first click = one corner, second click = the opposite
                       corner - a live rectangle previews between them, no
                       need to hold the mouse down
  n                    label this frame "no ring visible", advance
  u / Backspace        cancel the pending first corner if one is placed,
                       otherwise undo the last saved label and go back a frame
  q                    quit (already-saved labels are kept)
"""
from __future__ import annotations

import argparse
import json
import random
import tkinter as tk
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageTk

from mountnav.recorder.writer import read_episode

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_MARK = "#ff4040"
_CORE_FRACTION = 0.5  # central square (by side length) excluded as "hollow interior"
_TOP_SATURATION_PCT = 90  # sample from the most-saturated 10% of rim-band pixels


class _Sample:
    def __init__(self, episode: str, frame_idx: int, seq: int, image) -> None:
        self.episode = episode
        self.frame_idx = frame_idx
        self.seq = seq
        self.image = image


def _discover_episodes(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(d for d in root.iterdir() if d.is_dir() and (d / "manifest.json").exists())


def _load_pool(episode_dirs: list[Path]) -> list[_Sample]:
    pool: list[_Sample] = []
    for d in episode_dirs:
        try:
            manifest, frames, ticks = read_episode(d)
        except Exception as e:  # noqa: BLE001 - schema-stale episodes (old run1/run3/run4)
            print(f"skipping {d}: failed to load ({e})")
            continue
        for i, tick in enumerate(ticks):
            pool.append(_Sample(str(d), i, tick.seq, frames[i]))
    return pool


def _load_existing(out_path: Path) -> list[dict]:
    if out_path.exists():
        return json.loads(out_path.read_text())
    return []


def _sample_rim_hsv(image: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> list[float] | None:
    """Representative rim color within a bbox: excludes the central square
    (the hollow interior - background, not ring material) and, among what's
    left, prefers the most saturated pixels (more likely the bright rim
    itself than duller background still inside the box's corners)."""
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None
    core_x0 = x0 + int(bw * (1 - _CORE_FRACTION) / 2)
    core_x1 = x0 + int(bw * (1 + _CORE_FRACTION) / 2)
    core_y0 = y0 + int(bh * (1 - _CORE_FRACTION) / 2)
    core_y1 = y0 + int(bh * (1 + _CORE_FRACTION) / 2)

    region = image[y0:y1, x0:x1]
    hsv = cv2.cvtColor(region, cv2.COLOR_RGB2HSV).reshape(-1, 3).astype(np.float64)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    core_mask = (xx >= core_x0) & (xx < core_x1) & (yy >= core_y0) & (yy < core_y1)
    rim_hsv = hsv[~core_mask.reshape(-1)]
    if rim_hsv.size == 0:
        rim_hsv = hsv  # degenerate (tiny) bbox: nothing left outside the core, use it all
    if rim_hsv.size == 0:
        return None

    sat = rim_hsv[:, 1]
    threshold = np.percentile(sat, _TOP_SATURATION_PCT)
    top = rim_hsv[sat >= threshold]
    if top.size == 0:
        top = rim_hsv
    return np.median(top, axis=0).tolist()


def _to_uv(px: float, py: float, w: int, h: int) -> tuple[float, float]:
    return (px - w / 2) / (w / 2), (py - h / 2) / (h / 2)


class LabelTool:
    def __init__(self, samples: list[_Sample], out_path: Path) -> None:
        self.samples = samples
        self.out_path = out_path
        self.labels = _load_existing(out_path)
        self.idx = 0
        self._photo = None
        self._scale = 1.0
        self._offset = (0, 0)
        self._pending_corner: tuple[float, float] | None = None  # image-pixel coords
        self._marker_id: int | None = None
        self._preview_rect_id: int | None = None

        self.root = tk.Tk()
        self.root.title("MountNav ring labeling")
        self.root.configure(bg=_BG)
        self.root.geometry("900x760")

        self.header = tk.Label(self.root, font=("monospace", 11), fg=_FG_DIM, bg=_BG,
                                anchor="w", padx=8, pady=6)
        self.header.pack(fill="x")

        self.canvas = tk.Canvas(self.root, bg="black", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=8)
        self.canvas.bind("<Configure>", lambda e: self._draw())
        self.canvas.bind("<Button-1>", self._on_click)
        self.canvas.bind("<Motion>", self._on_motion)

        self.status = tk.Label(self.root, font=("monospace", 10), fg=_FG, bg=_BG,
                                anchor="w", padx=8, pady=6)
        self.status.pack(fill="x")

        self.root.bind("n", lambda e: self._label(None))
        self.root.bind("u", lambda e: self._undo())
        self.root.bind("<BackSpace>", lambda e: self._undo())
        self.root.bind("q", lambda e: self.root.destroy())

        self._draw()

    def _current(self) -> _Sample | None:
        return self.samples[self.idx] if self.idx < len(self.samples) else None

    def _draw(self) -> None:
        sample = self._current()
        n_done = len(self.labels)
        self.header.configure(
            text=f"{n_done}/{len(self.samples)} labeled  |  saving to {self.out_path}"
        )
        self._pending_corner = None
        self._marker_id = None
        self._preview_rect_id = None
        if sample is None:
            self.status.configure(text="all sampled frames labeled - press q to quit")
            self.canvas.delete("all")
            return

        h, w = sample.image.shape[:2]
        cw = self.canvas.winfo_width() or 800
        ch = self.canvas.winfo_height() or 600
        self._scale = min(cw / w, ch / h)
        disp_w, disp_h = max(1, int(w * self._scale)), max(1, int(h * self._scale))
        ox, oy = (cw - disp_w) // 2, (ch - disp_h) // 2
        self._offset = (ox, oy)

        image = Image.fromarray(sample.image).resize((disp_w, disp_h), Image.BILINEAR)
        self._photo = ImageTk.PhotoImage(image)
        self.canvas.delete("all")
        self.canvas.create_image(ox, oy, anchor="nw", image=self._photo)

        self.status.configure(
            text=f"{sample.episode}  frame_idx={sample.frame_idx} seq={sample.seq}  "
                 f"| click 2 opposite corners of the ring's full extent, 'n' = not visible, "
                 f"'u' = cancel/undo, 'q' = quit"
        )

    def _clamp_to_image(self, event, sample: _Sample) -> tuple[float, float] | None:
        ox, oy = self._offset
        px = (event.x - ox) / self._scale
        py = (event.y - oy) / self._scale
        h, w = sample.image.shape[:2]
        if not (0 <= px < w and 0 <= py < h):
            return None
        return px, py

    def _on_motion(self, event) -> None:
        if self._pending_corner is None:
            return
        ox, oy = self._offset
        x0c = self._pending_corner[0] * self._scale + ox
        y0c = self._pending_corner[1] * self._scale + oy
        if self._preview_rect_id is None:
            self._preview_rect_id = self.canvas.create_rectangle(
                x0c, y0c, event.x, event.y, outline=_ACCENT, width=2)
        else:
            self.canvas.coords(self._preview_rect_id, x0c, y0c, event.x, event.y)

    def _clear_pending(self) -> None:
        if self._preview_rect_id is not None:
            self.canvas.delete(self._preview_rect_id)
            self._preview_rect_id = None
        if self._marker_id is not None:
            self.canvas.delete(self._marker_id)
            self._marker_id = None
        self._pending_corner = None

    def _on_click(self, event) -> None:
        sample = self._current()
        if sample is None:
            return
        px_py = self._clamp_to_image(event, sample)
        if px_py is None:
            return
        px, py = px_py

        if self._pending_corner is None:
            self._pending_corner = (px, py)
            r = 4
            self._marker_id = self.canvas.create_oval(
                event.x - r, event.y - r, event.x + r, event.y + r, outline=_MARK, width=2)
            return

        x0p, y0p = self._pending_corner
        self._clear_pending()

        h, w = sample.image.shape[:2]
        x0, x1 = sorted((x0p, px))
        y0, y1 = sorted((y0p, py))
        x0i, y0i = int(x0), int(y0)
        x1i, y1i = min(w, max(x0i + 1, int(x1))), min(h, max(y0i + 1, int(y1)))

        hsv_estimate = _sample_rim_hsv(sample.image, x0i, y0i, x1i, y1i)
        u0, v0 = _to_uv(x0, y0, w, h)
        u1, v1 = _to_uv(x1, y1, w, h)
        self._label([u0, v0, u1, v1], hsv_estimate)

    def _label(self, bbox: list[float] | None, hsv_estimate: list[float] | None = None) -> None:
        sample = self._current()
        if sample is None:
            return
        self._clear_pending()
        self.labels.append({
            "episode": sample.episode, "frame_idx": sample.frame_idx, "seq": sample.seq,
            "bbox": bbox, "hsv_estimate": hsv_estimate,
        })
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        self.out_path.write_text(json.dumps(self.labels, indent=2))
        self.idx += 1
        self._draw()

    def _undo(self) -> None:
        if self._pending_corner is not None:
            self._clear_pending()
            return
        if not self.labels:
            return
        self.labels.pop()
        self.out_path.write_text(json.dumps(self.labels, indent=2))
        self.idx = max(0, self.idx - 1)
        self._draw()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("episodes", type=Path, nargs="*",
                     help="episode directories (default: auto-discover all of --episodes-root)")
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"),
                     help="used to auto-discover episodes when none are named explicitly")
    ap.add_argument("--n", type=int, default=30, help="how many frames to sample total")
    ap.add_argument("--out", type=Path, default=Path("data/labels/ring_bboxes.json"))
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    episode_dirs = args.episodes or _discover_episodes(args.episodes_root)
    if not episode_dirs:
        raise SystemExit(f"no episode directories given and none found under {args.episodes_root}")

    pool = _load_pool(episode_dirs)
    already = {(lbl["episode"], lbl["frame_idx"]) for lbl in _load_existing(args.out)}
    pool = [s for s in pool if (s.episode, s.frame_idx) not in already]

    rng = random.Random(args.seed)
    rng.shuffle(pool)
    samples = pool[:args.n]
    if not samples:
        raise SystemExit("nothing left to label (pool empty, or --out already covers it all)")

    print(f"sampled {len(samples)} frames from {len(episode_dirs)} episode(s) -> {args.out}")
    LabelTool(samples, args.out).run()


if __name__ == "__main__":
    main()