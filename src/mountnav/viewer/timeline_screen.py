"""Timeline screen - full random-access scrubber over one episode
(telemetry/action panels, play/pause/speed, slider - ported from scripts/
view_episode.py's `EpisodeViewer`), merged with click-to-relabel (any
frame, any time - unlike the random-batch screen's fixed queue) and a live
detector config panel so "viewer" and "labeler" are the same screen: this
*is* "viewer" whenever no relabeling happens, and "labeler" whenever it
does - no separate mode switch needed.

Detector predictions are computed lazily per displayed frame on a
background thread (not the old EpisodeViewer's upfront whole-episode batch
pass) so switching detector config live doesn't mean re-running over the
whole episode again, and scrubbing/playback never blocks on a slow
detector - results are cached per (detector rebuild epoch, frame_idx), and
at most one detection runs at a time, always chasing whatever frame is
newest by the time it finishes (see `_request_detection`'s docstring) -
this is what lets predictions actually update live during Play (space),
not just while paused/scrubbing: an earlier debounce-after-idle design
never fired during continuous playback at all, since a new frame kept
arriving before the debounce window elapsed.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from time import perf_counter
from tkinter import ttk
from typing import Callable

from mountnav.perception.dino_head import GOLD_HUE_MAX
from mountnav.recorder.writer import read_episode
from mountnav.schemas import Frame
from mountnav.viewer.canvas import FrameCanvas, to_uv
from mountnav.viewer.detector_config import DetectorConfigPanel, build_detector
from mountnav.viewer.labels_io import load_labels, remove_label, upsert_label
from mountnav.viewer.rim_color import sample_rim_hsv

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_FAIL = "#ff4040"
_ACCENT = "#39ff6a"
_GT_COLOR_GOLD = "#e0c040"
_GT_COLOR_BLUE = "#40a0ff"
_DEFAULT_SPEED = 1.0
_FADE_S = 0.2
_POLL_MS = 100

_ABILITY_STYLE = {
    "surge": ("#f2c94c", "#4a3d14"),
    "whirl": ("#ff8c1a", "#4a2d10"),
    "brake": ("#b366ff", "#2f1a4a"),
    "ascent": ("#4a90ff", "#14264a"),
}
_FALLBACK_STYLE = ("#ffb020", "#4a3410")
_DEFAULT_FILL = "#1a1a22"
_DEFAULT_OUTLINE = "#3a3a48"


def _lerp_hex(vivid: str, base: str, frac: float) -> str:
    v = tuple(int(vivid.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    mixed = tuple(round(v[i] * frac + b[i] * (1 - frac)) for i in range(3))
    return "#%02x%02x%02x" % mixed


def _race_state(telem) -> str:
    if telem.in_race:
        return "in race"
    if telem.race_starting:
        return "starting"
    return "not racing"


class TimelineScreen:
    def __init__(self, parent, episode_dir: Path, labels_path: Path,
                 on_back: Callable[[], None]) -> None:
        self.episode_dir = episode_dir
        self.labels_path = labels_path
        self.manifest, self.frames, self.ticks = read_episode(episode_dir)
        self.n = len(self.ticks)

        self.idx = 0
        self.playing = False
        self._last_action: tuple[float, float, str, bool, bool] | None = None
        self._fade_ability: str | None = None
        self._fade_start = 0.0
        self._fade_job: str | None = None
        self._play_job: str | None = None
        self._poll_job: str | None = None

        self._detector = None
        self._detector_epoch = 0
        self._perception_cache: dict[tuple[int, int], object] = {}
        self._detect_in_flight = False
        self._latest_wanted_idx: int | None = None
        self._q: queue.Queue = queue.Queue()

        self._load_gt()

        self.frame = tk.Frame(parent, bg=_BG)
        self.frame.rowconfigure(1, weight=1)
        self.frame.columnconfigure(0, weight=1)

        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=4)
        top.grid(row=0, column=0, sticky="ew")
        tk.Button(top, text="< Back", command=on_back,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        header = (f"{self.manifest.get('course', '?')}  |  {self.manifest.get('mount', '?')}  |  "
                  f"{self.n} ticks  |  {episode_dir}")
        tk.Label(top, text=header, font=("monospace", 9), fg=_FG_DIM, bg=_BG).pack(
            side="left", padx=12
        )

        body = tk.Frame(self.frame, bg=_BG)
        body.grid(row=1, column=0, sticky="nsew", padx=8)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1, minsize=280)

        self.canvas = FrameCanvas(body)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind_click(self._on_click)
        self.canvas.bind_motion(self._on_motion)

        side = tk.Frame(body, bg=_BG, padx=14)
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)

        detector_frame = tk.LabelFrame(side, text="detector", font=("monospace", 9), fg=_FG_DIM,
                                        bg=_BG, labelanchor="nw")
        detector_frame.pack(fill="x", pady=(0, 8))
        self.detector_panel = DetectorConfigPanel(detector_frame)
        self.detector_panel.frame.pack(fill="x", padx=6, pady=4)
        tk.Button(detector_frame, text="Apply", command=self._apply_detector, bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(anchor="w", padx=6, pady=(0, 4))
        self.detector_status = tk.Label(detector_frame, text="no detector", font=("monospace", 9),
                                         fg=_FG_DIM, bg=_BG)
        self.detector_status.pack(anchor="w", padx=6, pady=(0, 4))

        self.telem_label = tk.Label(side, font=("monospace", 11), fg=_FG, bg=_BG,
                                     justify="left", anchor="nw")
        self.telem_label.pack(fill="x", pady=(0, 8))

        self.input_canvas = tk.Canvas(side, bg="#1a1a22", highlightthickness=0, height=140)
        self.input_canvas.pack(fill="x", pady=(0, 8))
        self.input_canvas.bind("<Configure>", lambda _e: self._draw_input_vector())

        self.action_label = tk.Label(side, font=("monospace", 11), fg=_FG, bg=_BG,
                                      justify="left", anchor="nw")
        self.action_label.pack(fill="x", pady=(0, 8))

        self.label_status = tk.Label(side, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                                      justify="left", anchor="nw", wraplength=250)
        self.label_status.configure(
            text="click 2 opposite corners to (re)label this frame - 'n' = not visible, "
                 "'u' = clear this frame's label"
        )
        self.label_status.pack(fill="x")

        bottom = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        bottom.grid(row=2, column=0, sticky="ew")
        self.play_btn = tk.Button(bottom, text="Play [space]", command=self.toggle_play,
                                   bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.play_btn.pack(side="left")
        self.pos_label = tk.Label(bottom, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=14)
        self.pos_label.pack(side="left", padx=8)
        self.speed_mult = tk.DoubleVar(value=_DEFAULT_SPEED)
        self.speed_label = tk.Label(bottom, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=6)
        self.speed_label.pack(side="left")
        ttk.Scale(bottom, from_=0.1, to=4.0, orient="horizontal", length=100,
                  variable=self.speed_mult,
                  command=lambda _v: self._update_speed_label()).pack(side="left", padx=(2, 8))
        self._update_speed_label()
        self.slider = ttk.Scale(bottom, from_=0, to=max(0, self.n - 1), orient="horizontal",
                                 command=self._on_slider)
        self.slider.pack(side="left", fill="x", expand=True, padx=8)

        self._avg_fps = self._compute_avg_fps()
        self._base_delay_ms = 1000.0 / self._avg_fps

        self._root = self.frame.winfo_toplevel()
        self._root.bind("<Left>", lambda _e: self.step(-1))
        self._root.bind("<Right>", lambda _e: self.step(1))
        self._root.bind("<space>", lambda _e: self.toggle_play())
        self._root.bind("n", self._on_key_none)
        self._root.bind("u", self._on_key_clear)

        self._poll()
        self._render(0)

    def destroy(self) -> None:
        """Called by `ViewerApp._swap()` when navigating away - never call
        this from within the screen's own "< Back" handler too, or the
        app's swap would destroy an already-destroyed Tk frame."""
        self.playing = False
        if self._play_job is not None:
            self._root.after_cancel(self._play_job)
        if self._fade_job is not None:
            self._root.after_cancel(self._fade_job)
        if self._poll_job is not None:
            self._root.after_cancel(self._poll_job)
        self._root.unbind("<Left>")
        self._root.unbind("<Right>")
        self._root.unbind("<space>")
        self._root.unbind("n")
        self._root.unbind("u")
        self.frame.destroy()

    # -- ground truth -----------------------------------------------------------

    def _load_gt(self) -> None:
        """Unlike scripts/view_episode.py (gold-only, since it only ever
        scored a gold-only detector), this shows *any* label for the frame
        - it's an editing tool now, and the user may want to see/relabel a
        blue-ring box too. Gold vs. blue is color-coded on the overlay
        instead of filtered out, so it's never ambiguous which is shown."""
        episode_str = str(self.episode_dir)
        self.gt_bboxes: dict[int, tuple[list[float] | None, float | None]] = {}
        for lbl in load_labels(self.labels_path):
            if lbl["episode"] == episode_str:
                hue = lbl["hsv_estimate"][0] if lbl["hsv_estimate"] else None
                self.gt_bboxes[lbl["frame_idx"]] = (lbl["bbox"], hue)

    def _refresh_gt_overlay(self) -> None:
        entry = self.gt_bboxes.get(self.idx)
        if entry is None or entry[0] is None:
            self.canvas.set_gt_bbox(None)
            return
        bbox, hue = entry
        color = _GT_COLOR_BLUE if (hue is not None and hue >= GOLD_HUE_MAX) else _GT_COLOR_GOLD
        self.canvas.set_gt_bbox(bbox, color)

    # -- detector -----------------------------------------------------------------

    def _apply_detector(self) -> None:
        try:
            config = self.detector_panel.get_config()
        except ValueError as exc:
            self.detector_status.configure(text=str(exc), fg=_FAIL)
            return
        self.detector_status.configure(text="loading ...", fg=_FG_DIM)

        def worker() -> None:
            try:
                detector = build_detector(config)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("detector_error", str(exc)))
                return
            self._q.put(("detector_ready", (detector, config["kind"])))

        threading.Thread(target=worker, daemon=True).start()

    def _request_detection(self, idx: int) -> None:
        """Called on every `_render()`, including every frame during
        playback (space) - not debounced against a pause, since a pause
        never happens while playing and the original 150ms-after-idle
        debounce meant live prediction during playback never fired at all
        (playback re-renders faster than the debounce window, so it kept
        getting cancelled and rescheduled forever). Instead: at most one
        detection in flight at a time: if none is running, launch one for
        `idx` now; if one's already running, just remember `idx` as the
        latest wanted frame - when the in-flight job finishes, `_poll()`
        re-requests whatever's newest at that point. This self-throttles to
        whatever the detector can actually keep up with (every frame for a
        fast one, only the latest frame for a slow one) without an
        arbitrary timeout to tune."""
        if self._detector is None:
            self.canvas.set_pred(None)
            return
        key = (self._detector_epoch, idx)
        if key in self._perception_cache:
            self._apply_perception(key, self._perception_cache[key])
            return
        self._latest_wanted_idx = idx
        if self._detect_in_flight:
            return
        self._launch_detection(idx)

    def _launch_detection(self, idx: int) -> None:
        self._detect_in_flight = True
        key = (self._detector_epoch, idx)
        detector = self._detector
        tick = self.ticks[idx]
        image = self.frames[idx]

        def worker() -> None:
            try:
                perception = detector.detect(
                    Frame(seq=tick.seq, t_capture=tick.t_tick, image=image, telem=tick.telem))
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("detect_error", key, str(exc)))
                return
            self._q.put(("detect_done", key, perception))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_perception(self, key: tuple[int, int], perception) -> None:
        """Shows `perception` as long as it's from the *current detector*
        (`key[0] == self._detector_epoch`) - deliberately does NOT also
        require `key[1] == self.idx` (exact frame match). During
        continuous playback the displayed frame has essentially always
        moved on by the time a detection finishes (confirmed live: real
        DINOv2 detections completed for 44 distinct frames over one 5s
        playback burst, but the exact-frame check discarded every single
        one, so the overlay never updated at all - the actual bug behind
        "doesn't seem like it started to work live", 2026-08-17). A
        same-epoch prediction lagging the display by a frame or two during
        smooth playback is still the right thing to show - that lag *is*
        what "live" looks like for a detector slower than the frame rate.
        The window where this shows a position from a genuinely distant
        frame (e.g. a large slider jump landing while an old detection is
        still in flight) is bounded by however long that detection takes
        to finish, then immediately corrected by the next result."""
        self._perception_cache[key] = perception
        if key[0] != self._detector_epoch:
            return  # from a since-replaced detector - never show this
        if perception.target_uv is not None:
            self.canvas.set_pred(perception.target_uv, perception.target_scale)
        else:
            self.canvas.set_pred(None)

    def _poll(self) -> None:
        try:
            while True:
                item = self._q.get_nowait()
                kind = item[0]
                if kind == "detector_ready":
                    detector, detector_kind = item[1]
                    self._detector = detector
                    self._detector_epoch += 1
                    self.detector_status.configure(text=f"active: {detector_kind}", fg=_ACCENT)
                    self._request_detection(self.idx)
                elif kind == "detector_error":
                    self.detector_status.configure(text=item[1], fg=_FAIL)
                elif kind == "detect_done":
                    self._detect_in_flight = False
                    self._apply_perception(item[1], item[2])
                    if self._latest_wanted_idx is not None:
                        self._request_detection(self._latest_wanted_idx)
                elif kind == "detect_error":
                    self._detect_in_flight = False
                    if self._latest_wanted_idx is not None:
                        self._request_detection(self._latest_wanted_idx)
        except queue.Empty:
            pass
        self._poll_job = self._root.after(_POLL_MS, self._poll)

    # -- playback / navigation -----------------------------------------------

    def _compute_avg_fps(self, default: float = 30.0) -> float:
        game_times = [t.telem.game_time for t in self.ticks if t.telem is not None]
        if len(game_times) >= 2:
            span = max(game_times) - min(game_times)
        else:
            span = self.ticks[-1].t_tick - self.ticks[0].t_tick if self.n > 1 else 0.0
        return self.n / span if span > 0 else default

    def _update_speed_label(self) -> None:
        self.speed_label.configure(text=f"{self.speed_mult.get():.2f}x")

    def _on_slider(self, value: str) -> None:
        idx = int(float(value))
        if idx != self.idx:
            self._render(idx, update_slider=False)

    def step(self, delta: int) -> None:
        self._render(max(0, min(self.n - 1, self.idx + delta)))

    def toggle_play(self) -> None:
        self.playing = not self.playing
        self.play_btn.configure(text="Pause [space]" if self.playing else "Play [space]")
        if self.playing:
            self._play_tick()

    def _play_tick(self) -> None:
        if not self.playing:
            return
        if self.idx >= self.n - 1:
            self.playing = False
            self.play_btn.configure(text="Play [space]")
            return
        t0 = perf_counter()
        self._render(self.idx + 1, fast=True)
        render_cost_ms = (perf_counter() - t0) * 1000
        mult = max(0.05, self.speed_mult.get())
        delay_ms = max(1, round(self._base_delay_ms / mult - render_cost_ms))
        self._play_job = self._root.after(delay_ms, self._play_tick)

    def _render(self, idx: int, update_slider: bool = True, fast: bool = False) -> None:
        self.idx = idx
        if update_slider:
            self.slider.set(idx)

        self.canvas.show_image(self.frames[idx], fast=fast or self.playing)
        self._refresh_gt_overlay()
        self._request_detection(idx)

        tick = self.ticks[idx]
        self.pos_label.configure(text=f"{idx + 1}/{self.n}  seq={tick.seq}")
        self._render_telem(tick)
        self._render_action(tick)

    # -- side panels (ported from scripts/view_episode.py, unchanged) -----------

    def _render_telem(self, tick) -> None:
        t = tick.telem
        if t is None:
            self.telem_label.configure(text="telemetry\n----------\nDECODE FAILED", fg=_FAIL)
            return
        text = (
            "telemetry\n----------\n"
            f"x        {t.x:10.2f}\n"
            f"y        {t.y:10.2f}\n"
            f"facing   {t.facing:8.1f}°\n"
            f"glide    {t.glide_speed:8.2f}\n"
            f"ground   {t.ground_speed:8.2f}\n"
            f"charges  {t.charges:8.2f}\n"
            f"gliding={t.is_gliding!s:5} canGlide={t.can_glide!s:5}\n"
            f"flying={t.is_flying!s:5}  falling={t.is_falling!s:5}\n"
            f"race={_race_state(t):<11}  ring={t.ring_index}  "
            f"raceTime={t.race_time:.1f}\n"
            f"gameTime {t.game_time:10.2f}"
        )
        self.telem_label.configure(text=text, fg=_FG)

    def _render_action(self, tick) -> None:
        a = tick.action
        keys = " ".join(k.removeprefix("KEY_") for k in sorted(a.keys_held)) or "-"
        text = (
            "action\n------\n"
            f"ability  {a.ability}\n"
            f"source   {a.source}\n"
            f"state    {a.state}\n"
            f"dyaw     {a.dyaw:+8.1f}  (raw counts)\n"
            f"dpitch   {a.dpitch:+8.1f}  (raw counts)\n"
            f"LMB={a.mouse_left!s:5}  RMB={a.mouse_right!s:5}\n"
            f"keys     {keys}"
        )
        self.action_label.configure(text=text)
        self._last_action = (a.dyaw, a.dpitch, a.ability, a.mouse_left, a.mouse_right)
        if a.ability != "none":
            self._start_fade(a.ability)
        else:
            self._draw_input_vector()

    def _start_fade(self, ability: str) -> None:
        if self._fade_job is not None:
            self._root.after_cancel(self._fade_job)
        self._fade_ability = ability
        self._fade_start = perf_counter()
        self._animate_fade()

    def _animate_fade(self) -> None:
        self._draw_input_vector()
        if perf_counter() - self._fade_start >= _FADE_S:
            self._fade_ability = None
            self._fade_job = None
            self._draw_input_vector()
            return
        self._fade_job = self._root.after(16, self._animate_fade)

    def _draw_input_vector(self) -> None:
        if self._last_action is None:
            return
        dyaw, dpitch, _, mouse_left, mouse_right = self._last_action

        frac = 0.0
        vivid, fill_vivid = _FALLBACK_STYLE
        if self._fade_ability is not None:
            vivid, fill_vivid = _ABILITY_STYLE.get(self._fade_ability, _FALLBACK_STYLE)
            frac = max(0.0, 1.0 - (perf_counter() - self._fade_start) / _FADE_S)

        fill = _lerp_hex(fill_vivid, _DEFAULT_FILL, frac)
        outline = _lerp_hex(vivid, _DEFAULT_OUTLINE, frac)
        arrow_color = _lerp_hex(vivid, _ACCENT, frac)

        c = self.input_canvas
        w = c.winfo_width() or 180
        h = c.winfo_height() or 180
        cx, cy = w / 2, h / 2
        r = max(10, min(w, h) / 2 - 20)

        c.delete("all")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=fill, outline=outline, width=2)
        c.create_line(cx - r, cy, cx + r, cy, fill="#2a2a34")
        c.create_line(cx, cy - r, cx, cy + r, fill="#2a2a34")
        c.create_text(cx - 6, cy - r - 10, text="LMB", anchor="e",
                       fill=_ACCENT if mouse_left else _FG_DIM,
                       font=("monospace", 9, "bold" if mouse_left else "normal"))
        c.create_text(cx + 6, cy - r - 10, text="RMB", anchor="w",
                       fill=_ACCENT if mouse_right else _FG_DIM,
                       font=("monospace", 9, "bold" if mouse_right else "normal"))
        dx = max(-r, min(r, dyaw * 0.6))
        dy = max(-r, min(r, dpitch * 0.6))
        c.create_line(cx, cy, cx + dx, cy + dy, fill=arrow_color, width=3, arrow="last")
        if self._fade_ability is not None:
            c.create_text(cx, cy + r + 14, text=self._fade_ability.upper(), fill=vivid,
                           font=("monospace", 11, "bold"))

    # -- click-to-relabel -----------------------------------------------------

    def _on_motion(self, event) -> None:
        self.canvas.update_preview(event)

    def _on_click(self, event) -> None:
        px_py = self.canvas.image_coords(event)
        if px_py is None:
            return
        px, py = px_py

        if not self.canvas.has_pending_corner:
            self.canvas.start_pending_corner(event, px, py)
            return

        x0p, y0p = self.canvas.pop_pending_corner()
        image = self.frames[self.idx]
        h, w = image.shape[:2]
        x0, x1 = sorted((x0p, px))
        y0, y1 = sorted((y0p, py))
        x0i, y0i = int(x0), int(y0)
        x1i, y1i = min(w, max(x0i + 1, int(x1))), min(h, max(y0i + 1, int(y1)))

        hsv_estimate = sample_rim_hsv(image, x0i, y0i, x1i, y1i)
        u0, v0 = to_uv(x0, y0, w, h)
        u1, v1 = to_uv(x1, y1, w, h)
        self._save_label([u0, v0, u1, v1], hsv_estimate)

    def _on_key_none(self, _event=None) -> None:
        self._save_label(None, None)

    def _on_key_clear(self, _event=None) -> None:
        if self.canvas.has_pending_corner:
            self.canvas.clear_pending()
            return
        remove_label(self.labels_path, str(self.episode_dir), self.idx)
        self.gt_bboxes.pop(self.idx, None)
        self._refresh_gt_overlay()
        self.label_status.configure(text=f"cleared label for frame_idx={self.idx}", fg=_FG_DIM)

    def _save_label(self, bbox: list[float] | None, hsv_estimate: list[float] | None) -> None:
        self.canvas.clear_pending()
        tick = self.ticks[self.idx]
        upsert_label(self.labels_path, str(self.episode_dir), self.idx, tick.seq,
                     bbox, hsv_estimate)
        hue = hsv_estimate[0] if hsv_estimate else None
        self.gt_bboxes[self.idx] = (bbox, hue)
        self._refresh_gt_overlay()
        self.label_status.configure(text=f"saved label for frame_idx={self.idx}", fg=_ACCENT)
