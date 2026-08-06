#!/usr/bin/env python3
"""Episode inspector: browse a recorded episode's frames + telemetry + input.

Not the Phase 2 replay viewer (PROJECT.md §2.2 `src/mountnav/viewer/` — the
scrubber with predicted/ground-truth overlays and strip charts, which needs
the replay harness and a perception model, neither of which exist yet). This
is a lighter Phase-1-scoped tool: just look at what `scripts/record.py`
already wrote, to sanity-check a run.

Usage:
.venv/bin/python scripts/view_episode.py data/episodes/run1

Controls:
  Left / Right      step one frame back / forward
  drag the slider   jump to any tick instantly (frames are memmap'd, so
                     random access is free)
  Space             play / pause - constant rate, derived from n_frames /
                     game-clock span (shown in the header as "X fps avg"),
                     not per-frame local gaps, which are noisy since we only
                     ever catch a fraction of the game's own render rate;
                     the "speed" slider (bottom bar, 0.1x-4x, default
                     1.0x = that average rate) scales it

Panels:
  left    the captured frame (strip cropped out)
  right   telemetry (position/facing/speed/charges/race state+time/game
          clock) on top, an input-vector circle in the middle, the raw
          Action fields below - including every keyboard key currently
          held, not just the 4 mapped to `ability`
  circle  arrow = dyaw/dpitch direction; LMB/RMB labels above it show which
          mouse button was held (RMB is what makes WoW turn the character
          instead of just panning the camera); on an ability press the
          whole circle flashes that ability's color (surge=yellow,
          whirl=orange, brake=purple, ascent=blue) and fades back to
          neutral over 0.2s

The window is freely resizable — the frame image and input-vector circle
both rescale to fill whatever space they're given.
"""
from __future__ import annotations

import argparse
import tkinter as tk
from pathlib import Path
from time import perf_counter
from tkinter import ttk

from PIL import Image, ImageTk

from mountnav.recorder.writer import read_episode

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_FAIL = "#ff4040"
_INIT_DISPLAY_W = 960
_DEFAULT_SPEED = 1.0

_DEFAULT_FILL = "#1a1a22"
_DEFAULT_OUTLINE = "#3a3a48"
_FADE_S = 0.2

# (vivid outline/arrow color, muted fill) per ability, keyed to what each key
# actually does: forward = Surge Forward, boost = Whirling Surge,
# refund = vigor-regen brake, upwards = Skyward Ascent.
_ABILITY_STYLE = {
    "surge": ("#f2c94c", "#4a3d14"),   # forward - yellow
    "whirl": ("#ff8c1a", "#4a2d10"),   # boost - orange
    "brake": ("#b366ff", "#2f1a4a"),   # refund - purple
    "ascent": ("#4a90ff", "#14264a"),  # upwards - blue
}
_FALLBACK_STYLE = ("#ffb020", "#4a3410")  # any ability not in the table above


def _lerp_hex(vivid: str, base: str, frac: float) -> str:
    """frac=1 -> vivid, frac=0 -> base."""
    v = tuple(int(vivid.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(base.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    mixed = tuple(round(v[i] * frac + b[i] * (1 - frac)) for i in range(3))
    return "#%02x%02x%02x" % mixed


def _race_state(telem) -> str:
    """3-state view of the two raw aura flags (PROJECT.md §7 V9). Both false
    is the overwhelmingly common case; both true is a same-tick aura swap
    that shouldn't persist - in_race wins if it somehow happens."""
    if telem.in_race:
        return "in race"
    if telem.race_starting:
        return "starting"
    return "not racing"


class EpisodeViewer:
    def __init__(self, episode_dir: Path) -> None:
        self.manifest, self.frames, self.ticks = read_episode(episode_dir)
        self.n = len(self.ticks)
        if self.n == 0:
            raise SystemExit(f"{episode_dir}: no ticks")

        h, w = self.frames.shape[1:3]
        self._frame_aspect = w / h
        init_scale = min(1.0, _INIT_DISPLAY_W / w)
        self._init_disp_size = (int(w * init_scale), int(h * init_scale))

        self.playing = False
        self.idx = 0
        self._last_action: tuple[float, float, str, bool, bool] | None = None
        self._photo = None  # keep a reference, tkinter drops it otherwise
        self._canvas_img_id: int | None = None

        # Playback rate: n_frames / (game_time span), a single constant delay
        # per step - not per-frame local t_tick deltas. Locally we only ever
        # catch a fraction of the game's own render rate (addon_seq_gaps),
        # so which frames we happened to catch is noisy; the *count* of
        # frames against the *game clock's* elapsed span is the real,
        # low-noise capture rate, and playing at a constant rate derived
        # from it looks correct instead of jittery.
        self._avg_fps = self._compute_avg_fps()
        self._base_delay_ms = 1000.0 / self._avg_fps

        # Fade animation state: which ability last fired and when, so the
        # input-vector circle can flash its color then decay back to default
        # over _FADE_S real seconds, independent of playback/scrub speed.
        self._fade_ability: str | None = None
        self._fade_start: float = 0.0
        self._fade_job: str | None = None

        self.root = tk.Tk()
        self.root.title(f"MountNav episode viewer — {episode_dir}")
        self.root.configure(bg=_BG)
        self.root.geometry(f"{self._init_disp_size[0] + 380}x{self._init_disp_size[1] + 90}")
        self.root.minsize(640, 420)
        self.root.rowconfigure(1, weight=1)
        self.root.columnconfigure(0, weight=1)

        header_text = (
            f"{self.manifest.get('course', '?')}  |  {self.manifest.get('mount', '?')}  |  "
            f"{self.n} ticks  |  addon {self.manifest.get('addon_version', '?')}  |  "
            f"dropped {self.manifest.get('dropped_tick_fraction', 0):.2%}  |  "
            f"{self._avg_fps:.1f} fps avg (game clock, 1x)"
        )
        tk.Label(self.root, text=header_text, font=("monospace", 10), fg=_FG_DIM, bg=_BG,
                 anchor="w", padx=8, pady=4).grid(row=0, column=0, sticky="ew")

        body = tk.Frame(self.root, bg=_BG)
        body.grid(row=1, column=0, sticky="nsew", padx=8)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1, minsize=260)

        self.canvas = tk.Canvas(body, bg="black", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw_frame_image())

        side = tk.Frame(body, bg=_BG, padx=14)
        side.grid(row=0, column=1, sticky="nsew")
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)

        self.telem_label = tk.Label(side, font=("monospace", 12), fg=_FG, bg=_BG,
                                     justify="left", anchor="nw")
        self.telem_label.grid(row=0, column=0, sticky="new", pady=(0, 12))

        self.input_canvas = tk.Canvas(side, bg="#1a1a22", highlightthickness=0)
        self.input_canvas.grid(row=1, column=0, sticky="nsew", pady=(0, 12))
        self.input_canvas.bind("<Configure>", lambda e: self._draw_input_vector())

        self.action_label = tk.Label(side, font=("monospace", 12), fg=_FG, bg=_BG,
                                      justify="left", anchor="nw")
        self.action_label.grid(row=2, column=0, sticky="sew")

        bottom = tk.Frame(self.root, bg=_BG, padx=8, pady=8)
        bottom.grid(row=2, column=0, sticky="ew")

        self.play_btn = tk.Button(bottom, text="Play [space]", command=self.toggle_play,
                                   bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.play_btn.pack(side="left")

        self.pos_label = tk.Label(bottom, font=("monospace", 10), fg=_FG_DIM, bg=_BG, width=18)
        self.pos_label.pack(side="left", padx=8)

        tk.Label(bottom, text="speed", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(
            side="left", padx=(8, 2)
        )
        self.speed_mult = tk.DoubleVar(value=_DEFAULT_SPEED)
        self.speed_label = tk.Label(bottom, font=("monospace", 10), fg=_FG_DIM, bg=_BG, width=8)
        self.speed_label.pack(side="left")
        self._update_speed_label()
        self.speed_scale = ttk.Scale(
            bottom, from_=0.1, to=4.0, orient="horizontal", length=110,
            variable=self.speed_mult, command=lambda _v: self._update_speed_label(),
        )
        self.speed_scale.pack(side="left", padx=(2, 8))

        self.slider = ttk.Scale(bottom, from_=0, to=self.n - 1, orient="horizontal",
                                 command=self._on_slider)
        self.slider.pack(side="left", fill="x", expand=True, padx=8)

        self.root.bind("<Left>", lambda e: self.step(-1))
        self.root.bind("<Right>", lambda e: self.step(1))
        self.root.bind("<space>", lambda e: self.toggle_play())

        self._render(0)

    def _compute_avg_fps(self, default: float = 30.0) -> float:
        game_times = [t.telem.game_time for t in self.ticks if t.telem is not None]
        if len(game_times) >= 2:
            span = max(game_times) - min(game_times)
        else:
            span = self.ticks[-1].t_tick - self.ticks[0].t_tick  # no telem at all: fallback
        if span <= 0:
            return default
        return self.n / span

    def _update_speed_label(self) -> None:
        self.speed_label.configure(text=f"{self.speed_mult.get():.2f}x")

    def _on_slider(self, value: str) -> None:
        idx = int(float(value))
        if idx != self.idx:  # avoid re-entrant set()->command->render()->set() loop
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
        t_render0 = perf_counter()
        self._render(self.idx + 1)
        render_cost_ms = (perf_counter() - t_render0) * 1000
        # Constant target rate derived from the true average (n_frames over
        # the game clock's elapsed span, computed once in __init__) - not
        # per-frame local t_tick gaps. We only ever catch a fraction of the
        # game's own render rate (addon_seq_gaps), so which frame lands in
        # which real-time slot is noisy; the average against the game clock
        # is the low-noise number, and playing at a steady rate derived from
        # it looks right instead of jittery.
        #
        # Self-correcting: `after(delay_ms, ...)` waits delay_ms *from now*,
        # so if we naively scheduled the full target delay every time, the
        # actual cadence would be target_delay + render_cost, not
        # target_delay - this was silently stretching a 45s recording out
        # to ~90-220s depending on how expensive drawing that frame was.
        # Subtracting the measured render cost keeps real elapsed time
        # tracking the target; if rendering is ever slower than the target
        # rate allows, we just run flat-out (delay floors at 1ms) instead
        # of adding avoidable padding on top.
        mult = max(0.05, self.speed_mult.get())
        target_delay_ms = self._base_delay_ms / mult
        delay_ms = max(1, round(target_delay_ms - render_cost_ms))
        self.root.after(delay_ms, self._play_tick)

    def _render(self, idx: int, update_slider: bool = True) -> None:
        self.idx = idx
        if update_slider:
            self.slider.set(idx)

        self._draw_frame_image()

        tick = self.ticks[idx]
        self.pos_label.configure(text=f"{idx + 1}/{self.n}  seq={tick.seq}")
        self._render_telem(tick)
        self._render_action(tick)

    def _draw_frame_image(self) -> None:
        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if cw <= 1 or ch <= 1:  # not laid out yet
            cw, ch = self._init_disp_size

        scale = min(cw / self.frames.shape[2], ch / self.frames.shape[1])
        disp_w = max(1, int(self.frames.shape[2] * scale))
        disp_h = max(1, int(self.frames.shape[1] * scale))

        # NEAREST during playback is ~6x cheaper than BILINEAR (measured:
        # ~1.7ms vs ~11ms/frame) and was the dominant cost pushing real
        # playback well past the target rate - full quality isn't worth it
        # at video speed. Single-step/paused viewing still gets BILINEAR.
        resample = Image.NEAREST if self.playing else Image.BILINEAR
        image = Image.fromarray(self.frames[self.idx]).resize((disp_w, disp_h), resample)
        self._photo = ImageTk.PhotoImage(image)

        ox, oy = (cw - disp_w) // 2, (ch - disp_h) // 2
        if self._canvas_img_id is None:
            self._canvas_img_id = self.canvas.create_image(ox, oy, anchor="nw",
                                                             image=self._photo)
        else:
            # itemconfig + coords instead of delete("all") + create_image:
            # avoids Tk tearing down and rebuilding the canvas item every
            # single frame during playback.
            self.canvas.itemconfig(self._canvas_img_id, image=self._photo)
            self.canvas.coords(self._canvas_img_id, ox, oy)

    def _render_telem(self, tick) -> None:
        t = tick.telem
        if t is None:
            self.telem_label.configure(
                text="telemetry\n----------\nDECODE FAILED", fg=_FAIL,
            )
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
            self.root.after_cancel(self._fade_job)
        self._fade_ability = ability
        self._fade_start = perf_counter()
        self._animate_fade()

    def _animate_fade(self) -> None:
        self._draw_input_vector()
        if perf_counter() - self._fade_start >= _FADE_S:
            self._fade_ability = None
            self._fade_job = None
            self._draw_input_vector()  # one final draw, fully settled to default
            return
        self._fade_job = self.root.after(16, self._animate_fade)  # ~60fps animation

    def _draw_input_vector(self) -> None:
        if self._last_action is None:
            return
        dyaw, dpitch, _, mouse_left, mouse_right = self._last_action

        # Color comes from fade state (real elapsed time since the press),
        # not from whichever tick happens to be displayed right now — a
        # press should visibly decay over _FADE_S even if you've already
        # scrubbed a tick or two past it.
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

        # RMB held is what makes dyaw/dpitch mean "character turned" in WoW,
        # vs. LMB-only/neither which is just camera pan - surface both states
        # independently since either can be held at any time.
        c.create_text(cx - 6, cy - r - 10, text="LMB", anchor="e",
                       fill=_ACCENT if mouse_left else _FG_DIM,
                       font=("monospace", 9, "bold" if mouse_left else "normal"))
        c.create_text(cx + 6, cy - r - 10, text="RMB", anchor="w",
                       fill=_ACCENT if mouse_right else _FG_DIM,
                       font=("monospace", 9, "bold" if mouse_right else "normal"))

        # scale raw counts into the circle; clip rather than rescale per-frame
        # so vector length stays visually comparable tick-to-tick
        dx = max(-r, min(r, dyaw * 0.6))
        dy = max(-r, min(r, dpitch * 0.6))
        c.create_line(cx, cy, cx + dx, cy + dy, fill=arrow_color, width=3, arrow="last")

        if self._fade_ability is not None:
            c.create_text(cx, cy + r + 14, text=self._fade_ability.upper(), fill=vivid,
                           font=("monospace", 11, "bold"))

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("episode_dir", type=Path)
    args = ap.parse_args()
    EpisodeViewer(args.episode_dir).run()


if __name__ == "__main__":
    main()
