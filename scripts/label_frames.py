#!/usr/bin/env python3
"""Quick manual ring-center labeling tool.

Ring-center error (PROJECT.md §5.3 offline scoring) needs ground-truth ring
position, and nothing in the project produces that yet - no sanctioned API
gives ring world/screen position, and full geometric reprojection is a dead
end anyway (altitude and camera pitch are both already-documented lost
telemetry, PROJECT.md §3.1). Manual annotation of a small sample is the
practical path: pool frames from one or more recorded episodes, sample N at
random, click the ring center (or mark "no ring visible") on each. Labels
save incrementally, so an interrupted session loses nothing.

On a positive label, also samples the mean HSV of a small patch around the
click - meant to directly inform HsvRingDetector's --hsv-lower/--hsv-upper
(baseline_cv.py has never had a real color reference to calibrate against).

Usage:
.venv/bin/python scripts/label_frames.py data/episodes/run5 data/episodes/run6 \\
    --n 30 --out data/labels/ring_labels.json

Controls:
  click on the ring   label this frame positive at that point, advance
  n                   label this frame "no ring visible", advance
  u / Backspace       undo the last label, go back one frame
  q                   quit (already-saved labels are kept)
"""
from __future__ import annotations

import argparse
import json
import random
import tkinter as tk
from pathlib import Path

import cv2
from PIL import Image, ImageTk

from mountnav.recorder.writer import read_episode

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_MARK = "#ff4040"
_PATCH_RADIUS_PX = 3


class _Sample:
    def __init__(self, episode: str, frame_idx: int, seq: int, image) -> None:
        self.episode = episode
        self.frame_idx = frame_idx
        self.seq = seq
        self.image = image


def _load_pool(episode_dirs: list[Path]) -> list[_Sample]:
    pool: list[_Sample] = []
    for d in episode_dirs:
        manifest, frames, ticks = read_episode(d)
        for i, tick in enumerate(ticks):
            pool.append(_Sample(str(d), i, tick.seq, frames[i]))
    return pool


def _load_existing(out_path: Path) -> list[dict]:
    if out_path.exists():
        return json.loads(out_path.read_text())
    return []


class LabelTool:
    def __init__(self, samples: list[_Sample], out_path: Path) -> None:
        self.samples = samples
        self.out_path = out_path
        self.labels = _load_existing(out_path)
        self.idx = 0
        self._photo = None
        self._scale = 1.0
        self._offset = (0, 0)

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
                 f"| click ring center, 'n' = not visible, 'u' = undo, 'q' = quit"
        )

    def _on_click(self, event) -> None:
        sample = self._current()
        if sample is None:
            return
        ox, oy = self._offset
        px = (event.x - ox) / self._scale
        py = (event.y - oy) / self._scale
        h, w = sample.image.shape[:2]
        if not (0 <= px < w and 0 <= py < h):
            return  # click landed outside the image (in the letterbox margin)

        r = _PATCH_RADIUS_PX
        y0, y1 = max(0, int(py) - r), min(h, int(py) + r + 1)
        x0, x1 = max(0, int(px) - r), min(w, int(px) + r + 1)
        patch = sample.image[y0:y1, x0:x1]
        hsv_patch = cv2.cvtColor(patch, cv2.COLOR_RGB2HSV)
        mean_hsv = hsv_patch.reshape(-1, 3).mean(axis=0).tolist()

        uv = [(px - w / 2) / (w / 2), (py - h / 2) / (h / 2)]
        self._label(uv, mean_hsv)

    def _label(self, uv: list[float] | None, mean_hsv: list[float] | None = None) -> None:
        sample = self._current()
        if sample is None:
            return
        self.labels.append({
            "episode": sample.episode, "frame_idx": sample.frame_idx, "seq": sample.seq,
            "uv": uv, "mean_hsv": mean_hsv,
        })
        self.out_path.parent.mkdir(parents=True, exist_ok=True)
        self.out_path.write_text(json.dumps(self.labels, indent=2))
        self.idx += 1
        self._draw()

    def _undo(self) -> None:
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
    ap.add_argument("episodes", type=Path, nargs="+", help="one or more episode directories")
    ap.add_argument("--n", type=int, default=30, help="how many frames to sample total")
    ap.add_argument("--out", type=Path, default=Path("data/labels/ring_labels.json"))
    ap.add_argument("--seed", type=int, default=None)
    args = ap.parse_args()

    pool = _load_pool(args.episodes)
    already = {(lbl["episode"], lbl["frame_idx"]) for lbl in _load_existing(args.out)}
    pool = [s for s in pool if (s.episode, s.frame_idx) not in already]

    rng = random.Random(args.seed)
    rng.shuffle(pool)
    samples = pool[:args.n]
    if not samples:
        raise SystemExit("nothing left to label (pool empty, or --out already covers it all)")

    print(f"sampled {len(samples)} frames from {len(args.episodes)} episode(s) -> {args.out}")
    LabelTool(samples, args.out).run()


if __name__ == "__main__":
    main()