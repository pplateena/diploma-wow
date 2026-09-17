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
from dataclasses import replace

import numpy as np

import tkinter as tk
from pathlib import Path
from time import perf_counter
from tkinter import colorchooser, filedialog, ttk
from typing import Callable

from mountnav.actuation.tk_fields import bind_name_typeahead
from mountnav.perception.coherence import CoherenceConfig
from mountnav.perception.boxes import DEFAULT_IOS_THRESHOLD
from mountnav.perception.fallback import FallbackDetector
from mountnav.recorder.plan import (
    DEFAULT_PLAN_PATH, EDITABLE_FIELDS, KINDS, MODES, SECTIONS_KNOWN, PlanEntry,
    distinct_values,
    entry_for,
    load_plan,
    upsert_entry,
)
from mountnav.recorder.writer import has_frame, read_episode, stored_ticks
from mountnav.schemas import Frame
from mountnav.stages import default_model, default_stage, kind_dir
from mountnav.viewer.canvas import FrameCanvas, to_uv
from mountnav.viewer.comparison import PolicyPipeline, PursuitPipeline, next_color, recorded_deg_s
from mountnav.viewer.detector_config import (
    DetectorConfigPanel, build_detector, build_perceiver, config_label,
    config_models,
)
from mountnav.viewer.class_prompt import ClassPrompt
from mountnav.viewer import course_routes
from mountnav.viewer.courses import (
    NO_SOURCE, PLAN, CourseId, plan_courses, resolve_from_plan,
)
from mountnav.viewer.label_colors import (
    CLASS_COLORS, DETECTOR_CLASS_ALIASES, box_overlay, detector_class_color,
    dim,
)
from mountnav.viewer.boxes_geom import box_iou, clamp_box, is_degenerate
from mountnav.viewer.labels_io import (
    CURRENT, NEXT, add_box, boxes_of, load_labels, pop_last_box, remove_label, set_label,
)
from mountnav.viewer.rich_detections import (
    YOLO_DISPLAY_FLOOR, BoxesPipeline, DecisionPipeline, ScoreGridPipeline)
from mountnav.viewer.takeover import load_policy_log
from mountnav.viewer.timeline_bar import TimelineBar
from mountnav.viewer.tk_utils import (
    bind_mousewheel, collapsible_panel, repaint_now, text_input_focused,
)
from mountnav.viewer.timing import log, phase
from mountnav.viewer.trim import trim_episode

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_FAIL = "#ff4040"
_WARN = "#e0a040"   # compacted-episode marker
_ACCENT = "#39ff6a"
_GT_COLOR_GOLD = "#e0c040"
#: "recorded" arrow color while `policy.jsonl` says the current frame is a
#: takeover - it's the human's grab, not the policy's output, and white
#: reads as "this is the odd one out" against the palette below.
_TAKEOVER_RECORDED = "#ffffff"
#: The policy's own `predicted_deg_s` for this frame - always drawn
#: alongside "recorded" when a `policy.jsonl` sidecar exists, since outside
#: takeover the two should track each other (a divergence there is itself
#: informative) and during takeover it's specifically what would have been
#: inserted had the human not taken over.
_PREDICTED = "#40c0ff"
_DEFAULT_SPEED = 1.0
_FADE_S = 0.2
_POLL_MS = 100

#: Playback prefetch (2026-08-27, "predictions lag the frame during
#: autoplay"). Async results used to reach the canvas only on the `_POLL_MS`
#: tick, so the overlay refreshed at 10 Hz against a 30 Hz image and every
#: drawn detection was ~5 frames old REGARDLESS of detector speed. Playback
#: now drains the queue on its own tick (`_play_tick`) and asks each
#: detector for a frame *ahead* of the one on screen, sized by its own
#: measured cost, so the result is already cached when playback arrives and
#: the overlay belongs to the frame under it.
_MAX_LEAD_FRAMES = 30
#: EMA weight on the newest detection time - fast enough to react to a
#: detector swap, slow enough not to chase one stalled frame.
_LATENCY_ALPHA = 0.3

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


def format_telem_text(telem) -> str:
    """Shared with `label_review_screen.py` so the review screen's side
    panel reads identically to this one's, not a second copy that can
    drift."""
    if telem is None:
        return "telemetry\n----------\nDECODE FAILED"
    t = telem
    return (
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


def format_action_text(action) -> str:
    """See `format_telem_text` - shared with `label_review_screen.py`."""
    a = action
    keys = " ".join(k.removeprefix("KEY_") for k in sorted(a.keys_held)) or "-"
    return (
        "action\n------\n"
        f"ability  {a.ability}\n"
        f"source   {a.source}\n"
        f"state    {a.state}\n"
        f"dyaw     {a.dyaw:+8.1f}  (raw counts)\n"
        f"dpitch   {a.dpitch:+8.1f}  (raw counts)\n"
        f"LMB={a.mouse_left!s:5}  RMB={a.mouse_right!s:5}\n"
        f"keys     {keys}"
    )


def stored_ranges(ticks) -> list[tuple[int, int]]:
    """Contiguous runs of stored ticks as inclusive `(lo, hi)` pairs.

    The timeline bar paints one strip per run rather than one per tick: a
    pruned episode keeps ~1,500 ticks in ~16 runs, and the bar's redraw is
    already an O(width x frames) loop."""
    runs: list[tuple[int, int]] = []
    for tick in ticks:
        tick = int(tick)
        if runs and tick == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], tick)
        else:
            runs.append((tick, tick))
    return runs


class TimelineScreen:
    def __init__(self, parent, episode_dir: Path, labels_path: Path,
                 on_back: Callable[[], None], stage: str | None = None,
                 review_only: bool = False,
                 plan_path: Path = DEFAULT_PLAN_PATH,
                 routes_root: Path | None = None) -> None:
        self.episode_dir = episode_dir
        self.labels_path = labels_path
        self.stage = stage or default_stage()
        # course-route marking (`mountnav.viewer.course_routes`). Both are
        # threaded through rather than read from a hardcoded relative path,
        # the same way `PickerScreen` takes `plan_path` - so a test can point
        # at its own registry and its own route tree instead of the real ones.
        self.plan_path = plan_path
        self.routes_root = routes_root
        # read-only review mode (2026-08-24, picker's "review" checkbox):
        # navigation is restricted to labeled frames only (`_labeled_idxs`
        # below), relabeling/trim key bindings are never bound at all, and
        # Play/space auto-advances through only that subset - see
        # `_play_tick`/`step`/`_on_slider`. Everything else (detector
        # panel, comparisons, showcase) stays live, since none of it writes
        # to the label file.
        self._review_only = review_only
        # the box currently being classified - drawn while the prompt is open
        self._pending_box: dict | None = None
        with phase("timeline: read_episode", f"({episode_dir.name})"):
            self.manifest, self.frames, self.ticks = read_episode(episode_dir)
        self.n = len(self.ticks)
        # A PRUNED episode stores frames only around its takeover spans, so
        # most ticks have no pixels and - in 52 of the 55 pruned episodes on
        # disk - tick 0 is one of them. Opening on tick 0 raised
        # `FrameNotStored` inside this constructor, i.e. the screen did not
        # open at all. Everything else about a tick (telemetry, action,
        # takeover, route marks) is complete either way, because pruning
        # rewrites only `frames.bin`.
        self._stored = [int(i) for i in stored_ticks(self.frames)]
        self.sparse = bool(self.manifest.get("frames_pruned"))
        log(f"timeline: {self.n} ticks, "
            f"{len(self._stored)} with frames" if self.sparse
            else f"timeline: {self.n} ticks, frames {self.frames.shape}")

        self.idx = self._stored[0] if (self.sparse and self._stored) else 0
        self._stored_pos = {tick: i for i, tick in enumerate(self._stored)}
        self._placeholder_img: np.ndarray | None = None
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
        #: newest same-epoch perception, whatever frame it was computed
        #: for - what `_draw_pred` falls back to when the detector cannot
        #: keep up with playback and the displayed frame has no result.
        self._latest_perception: tuple[int, object] | None = None
        #: EMA of `Detector.detect` wall time, in ms; written from the
        #: worker thread (a lone float assignment), read on the UI thread
        #: to size the playback prefetch.
        self._detect_ms: float | None = None
        self._q: queue.Queue = queue.Queue()

        # T2 comparison pipelines - each pipeline id is permanent for its
        # own lifetime (no "epoch" concept like the single detector above:
        # a pipeline is never rebuilt in place, only added/removed), so
        # the cache just keys on (pipeline id, frame idx) directly.
        self._comparisons: list[PursuitPipeline | PolicyPipeline] = []
        self._next_cmp_id = 1
        self._cmp_rows: dict[int, tk.Frame] = {}
        self._cmp_cache: dict[tuple[int, int], tuple[float, float] | None] = {}
        self._cmp_in_flight: set[int] = set()
        self._cmp_wanted: dict[int, int] = {}
        self._cmp_shown: dict[int, tuple[float, float] | None] = {}
        self._cmp_dots: dict[int, list[dict]] = {}

        # trim mode: 'c' -> mark start, 'c' again -> mark end + show confirm
        self._trim_start: int | None = None
        self._trim_end: int | None = None

        # course-route marking (2026-09-08): 'r' marks the frame where the
        # player passes THROUGH a ring, 'R' removes the mark nearest the
        # playhead. The mark's world position comes from that frame's own
        # telemetry, and frame order is ring order - see
        # `mountnav.viewer.course_routes`. Resolved once here rather than per
        # keypress: the course is a property of the episode and cannot change
        # while it is open.
        self._course_id = self._resolve_course()
        # Which race MODE this episode was flown in, from its own manifest.
        # A route is keyed by (course, mode) because different modes can have
        # different checkpoint sets - see `course_routes`. Read here, not
        # asked of the operator: the manifest is the only record of it, and a
        # mode picked in the viewer could disagree with what was flown.
        self._mode = course_routes.manifest_mode(self.manifest)
        self._route_marks: list[dict] = self._load_route_marks()
        self._route_rows: list[tk.Frame] = []

        # round 2: raw multi-detection ("eyeball everything") display
        # pipelines - same id/cache/in-flight/wanted/shown shape as the
        # comparisons block above, mirrored deliberately (see
        # docs/deprecated/planning/DONE_label_view_detections_tasks.md).
        self._rich_pipelines: list[BoxesPipeline | ScoreGridPipeline] = []
        # Tk BooleanVars must outlive the widget that reads them, or the
        # trace fires against a collected variable
        self._rich_vars: dict[int, list] = {}
        self._next_rich_id = 1
        self._rich_rows: dict[int, tk.Frame] = {}
        self._rich_cache: dict[tuple[int, int], object] = {}
        self._rich_in_flight: set[int] = set()
        self._rich_wanted: dict[int, int] = {}
        #: newest result per pipeline, whatever frame it came from - the
        #: playback fallback, mirroring `_latest_perception`. What actually
        #: gets drawn is `_rich_display_result`, which prefers the result
        #: computed for the frame on screen.
        self._rich_latest: dict[int, object] = {}
        self._rich_stat_labels: dict[int, tk.Label] = {}

        self._load_gt()
        # frame indices with any label record at all (boxes, an explicit
        # "no ring visible" negative, or a skip) - exactly `has_label`'s
        # definition, computed once here since `_load_gt` already built the
        # same key set. Empty in review mode means nothing to review.
        self._labeled_idxs: list[int] = sorted(self.gt_boxes)
        self._labeled_pos: dict[int, int] = {idx: pos for pos, idx in enumerate(self._labeled_idxs)}
        if self._review_only and self._labeled_idxs:
            self.idx = self._labeled_idxs[0]

        self.frame = tk.Frame(parent, bg=_BG)
        self.frame.rowconfigure(1, weight=1)
        self.frame.columnconfigure(0, weight=1)

        log("timeline: building widgets ...")
        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=4)
        top.grid(row=0, column=0, sticky="ew")
        tk.Button(top, text="< Back", command=on_back,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        header = (f"{self.manifest.get('course', '?')}  |  {self.manifest.get('mount', '?')}  |  "
                  f"{self.n} ticks  |  {episode_dir}")
        self._header_label = tk.Label(top, text=header, font=("monospace", 9),
                                       fg=_FG_DIM, bg=_BG)
        self._header_label.pack(side="left", padx=12)
        tk.Button(top, text="Edit plan", command=self._on_edit_plan,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        self._plan_badge = tk.Label(top, text="", font=("monospace", 9),
                                     fg=_WARN, bg=_BG)
        self._plan_badge.pack(side="left", padx=(8, 0))
        self._refresh_plan_badge()

        body = tk.Frame(self.frame, bg=_BG)
        body.grid(row=1, column=0, sticky="nsew", padx=8)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=1, minsize=280)

        self.canvas = FrameCanvas(body)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        if not self._review_only:
            self.canvas.bind_click(lambda e: self._on_click(e, CURRENT))
            self.canvas.bind_right_click(lambda e: self._on_click(e, NEXT))
            self.canvas.bind_motion(self._on_motion)

        # side panel is scrollable - detector + comparisons + raw detections
        # + telemetry/action/label-status together are routinely taller
        # than the window (2026-08-23 UI report: "panels are taking too
        # much space"). `side` keeps meaning "the frame to pack side-panel
        # widgets into" for every line below, unchanged - only what's
        # *around* it changed (a Canvas viewport + Scrollbar instead of a
        # plain grid cell).
        side_outer = tk.Frame(body, bg=_BG)
        side_outer.grid(row=0, column=1, sticky="nsew")
        side_outer.rowconfigure(0, weight=1)
        side_outer.columnconfigure(0, weight=1)

        side_canvas = tk.Canvas(side_outer, bg=_BG, highlightthickness=0)
        side_scrollbar = ttk.Scrollbar(side_outer, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scrollbar.set)
        side_canvas.grid(row=0, column=0, sticky="nsew")
        side_scrollbar.grid(row=0, column=1, sticky="ns")
        bind_mousewheel(side_canvas)

        side = tk.Frame(side_canvas, bg=_BG, padx=14)
        side.columnconfigure(0, weight=1)
        side_window = side_canvas.create_window((0, 0), window=side, anchor="nw")
        side.bind("<Configure>",
                  lambda _e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>",
                         lambda e: side_canvas.itemconfig(side_window, width=e.width))

        self.pos_label = tk.Label(side, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                                   anchor="w")
        self.pos_label.pack(fill="x", pady=(0, 8))

        trim_frame = tk.Frame(side, bg=_BG)
        trim_frame.pack(fill="x", pady=(0, 8))
        self._trim_status = tk.Label(trim_frame, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                                      anchor="w", justify="left", wraplength=250)
        self._trim_status.pack(fill="x")
        self._trim_btns = tk.Frame(trim_frame, bg=_BG)
        self._trim_confirm_btn = tk.Button(self._trim_btns, text="Confirm trim (permanent)",
                                            command=self._confirm_trim, bg="#204020", fg=_FG,
                                            activebackground="#2a5a2a")
        self._trim_confirm_btn.pack(side="left")
        self._trim_cancel_btn = tk.Button(self._trim_btns, text="Cancel", command=self._cancel_trim,
                                           bg="#402020", fg=_FG, activebackground="#5a2a2a")
        self._trim_cancel_btn.pack(side="left", padx=(4, 0))

        # -- course route (ring marks) -------------------------------------
        # Collapsible, and closed by default: this is a per-course pass done
        # once, not something the labelling flow looks at every frame.
        route_frame = collapsible_panel(side, "course route", initial_open=False)
        self._route_header = tk.Label(route_frame, font=("monospace", 9), fg=_FG_DIM,
                                       bg=_BG, anchor="w", justify="left", wraplength=250)
        self._route_header.pack(fill="x", padx=6, pady=(4, 0))
        self._route_status = tk.Label(route_frame, font=("monospace", 9), fg=_FG_DIM,
                                       bg=_BG, anchor="w", justify="left", wraplength=250)
        self._route_status.pack(fill="x", padx=6)
        # one row per mark - only THIS episode's, never the other run of the
        # same course: a list mixing two runs reads as editing someone else's
        # marks, and the cross-check between runs is a reporting job
        # (`scripts/ring_map_stats.py`), not an editing one
        self._route_list = tk.Frame(route_frame, bg=_BG)
        self._route_list.pack(fill="x", padx=6, pady=(2, 4))

        log("timeline: ... decision panel")
        detector_frame = collapsible_panel(side, "decision")
        tk.Label(detector_frame,
                 text="THE pipeline: what the bot would actually do on this frame. "
                      "one detector (+fallback), one fused target, one action. "
                      "for side-by-side comparison use `showcase` below instead.",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG, anchor="w", wraplength=250,
                 justify="left").pack(fill="x", padx=6, pady=(4, 0))
        self.detector_panel = DetectorConfigPanel(detector_frame, stage=stage,
                                                  prefs_key="decision")
        self.detector_panel.frame.pack(fill="x", padx=6, pady=4)

        tk.Label(detector_frame, text="fallback (optional - tried only when the primary "
                                       "finds nothing; leave 'none')", font=("monospace", 8),
                 fg=_FG_DIM, bg=_BG, anchor="w", wraplength=250).pack(fill="x", padx=6,
                                                                        pady=(4, 0))
        self.fallback_panel = DetectorConfigPanel(detector_frame, stage=stage,
                                                  prefs_key="fallback")
        self.fallback_panel.frame.pack(fill="x", padx=6, pady=4)

        tk.Button(detector_frame, text="Apply", command=self._apply_detector, bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(anchor="w", padx=6, pady=(0, 4))
        self.detector_status = tk.Label(detector_frame, text="no detector", font=("monospace", 9),
                                         fg=_FG_DIM, bg=_BG)
        self.detector_status.pack(anchor="w", padx=6, pady=(0, 4))

        log("timeline: ... comparisons panel")
        cmp_frame = collapsible_panel(side, "comparisons")
        tk.Label(cmp_frame, text="recorded = red, always shown (white during a policy.jsonl "
                                  "takeover - that's the human's grab, not the policy's "
                                  "output). predicted = blue, shown whenever this episode has "
                                  "a policy.jsonl sidecar - what the policy wanted; during "
                                  "takeover that's what would have been inserted but wasn't. "
                                  "each comparison added below gets its own color, drawn as an "
                                  "arrow from screen center.",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG, anchor="w",
                 wraplength=250, justify="left").pack(fill="x", padx=6, pady=(4, 0))

        add_row = tk.Frame(cmp_frame, bg=_BG)
        add_row.pack(fill="x", padx=6, pady=4)
        self._cmp_kind_var = tk.StringVar(value="pursuit")
        ttk.Combobox(add_row, textvariable=self._cmp_kind_var, values=["pursuit", "policy"],
                     state="readonly", width=8).grid(row=0, column=0, columnspan=2, sticky="w",
                                                      pady=1)
        tk.Label(add_row, text="k_p / k_lead (pursuit)", font=("monospace", 8), fg=_FG_DIM,
                 bg=_BG).grid(row=1, column=0, sticky="w")
        kp_kl = tk.Frame(add_row, bg=_BG)
        kp_kl.grid(row=1, column=1, sticky="w")
        self._cmp_kp_var = tk.StringVar(value="30.0")
        tk.Entry(kp_kl, textvariable=self._cmp_kp_var, width=6, bg="#1a1a22", fg=_FG,
                 insertbackground=_FG).pack(side="left")
        self._cmp_klead_var = tk.StringVar(value="1.0")
        tk.Entry(kp_kl, textvariable=self._cmp_klead_var, width=6, bg="#1a1a22", fg=_FG,
                 insertbackground=_FG).pack(side="left", padx=(4, 0))
        tk.Label(add_row, text="policy weights", font=("monospace", 8), fg=_FG_DIM,
                 bg=_BG).grid(row=2, column=0, sticky="w")
        pw_row = tk.Frame(add_row, bg=_BG)
        pw_row.grid(row=2, column=1, sticky="w")
        self._cmp_policy_weights_var = tk.StringVar(
            value=str(default_model("policy", stage)))
        tk.Entry(pw_row, textvariable=self._cmp_policy_weights_var, width=16, bg="#1a1a22",
                 fg=_FG, insertbackground=_FG).pack(side="left")
        tk.Button(pw_row, text="...", command=self._browse_policy_weights, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48", width=2).pack(side="left", padx=(2, 0))

        tk.Button(cmp_frame, text="Add comparison (pursuit uses the detector panel above)",
                  command=self._add_comparison, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48", wraplength=240).pack(anchor="w", padx=6,
                                                                     pady=(0, 4))
        self._cmp_status = tk.Label(cmp_frame, text="", font=("monospace", 8), fg=_FG_DIM,
                                     bg=_BG, anchor="w", wraplength=250, justify="left")
        self._cmp_status.pack(fill="x", padx=6, pady=(0, 4))
        self._cmp_rows_frame = tk.Frame(cmp_frame, bg=_BG)
        self._cmp_rows_frame.pack(fill="x", padx=6, pady=(0, 4))

        log("timeline: ... showcase panel")
        rich_frame = collapsible_panel(side, "showcase")
        tk.Label(rich_frame,
                 text="independent observers, for comparison. each one carries its OWN "
                      "weights and thresholds - nothing is inherited from `decision`, and "
                      "removing every showcase cannot change what `decision` reports. "
                      "shows raw output: every box, every patch score, never a fused pick.",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG, anchor="w", wraplength=250,
                 justify="left").pack(fill="x", padx=6, pady=(4, 0))

        # its own detector config - the whole point of the redesign
        self.showcase_panel = DetectorConfigPanel(rich_frame, stage=stage,
                                                  prefs_key="showcase")
        self.showcase_panel.frame.pack(fill="x", padx=6, pady=4)

        rich_add_row = tk.Frame(rich_frame, bg=_BG)
        rich_add_row.pack(fill="x", padx=6, pady=4)
        tk.Label(rich_add_row, text="display thr.", font=("monospace", 8),
                 fg=_FG_DIM, bg=_BG).grid(row=0, column=0, sticky="w")
        self._rich_threshold_var = tk.StringVar(value=str(YOLO_DISPLAY_FLOOR))
        tk.Entry(rich_add_row, textvariable=self._rich_threshold_var, width=6, bg="#1a1a22",
                 fg=_FG, insertbackground=_FG).grid(row=0, column=1, sticky="w")
        tk.Label(rich_add_row, text="de-dupe IoS", font=("monospace", 8),
                 fg=_FG_DIM, bg=_BG).grid(row=1, column=0, sticky="w")
        dd_row = tk.Frame(rich_add_row, bg=_BG)
        dd_row.grid(row=1, column=1, sticky="w")
        self._rich_dedupe_var = tk.BooleanVar(value=False)
        tk.Checkbutton(dd_row, variable=self._rich_dedupe_var, bg=_BG, fg=_FG,
                        activebackground=_BG, selectcolor="#1a1a22",
                        highlightthickness=0, bd=0).pack(side="left")
        self._rich_dedupe_ios_var = tk.StringVar(value=str(DEFAULT_IOS_THRESHOLD))
        tk.Entry(dd_row, textvariable=self._rich_dedupe_ios_var, width=5, bg="#1a1a22",
                 fg=_FG, insertbackground=_FG).pack(side="left", padx=(2, 0))

        tk.Button(rich_frame, text="Add showcase", command=self._add_rich_detection,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(anchor="w", padx=6,
                                                                           pady=(0, 4))
        self._rich_status = tk.Label(rich_frame, text="", font=("monospace", 8), fg=_FG_DIM,
                                      bg=_BG, anchor="w", wraplength=250, justify="left")
        self._rich_status.pack(fill="x", padx=6, pady=(0, 4))
        self._rich_rows_frame = tk.Frame(rich_frame, bg=_BG)
        self._rich_rows_frame.pack(fill="x", padx=6, pady=(0, 4))

        self.telem_label = tk.Label(side, font=("monospace", 11), fg=_FG, bg=_BG,
                                     justify="left", anchor="nw")
        self.telem_label.pack(fill="x", pady=(0, 8))

        self.input_canvas = tk.Canvas(side, bg="#1a1a22", highlightthickness=0, height=140)
        self.input_canvas.pack(fill="x", pady=(0, 8))
        self.input_canvas.bind("<Configure>", lambda _e: self._draw_input_vector())

        self.action_label = tk.Label(side, font=("monospace", 11), fg=_FG, bg=_BG,
                                      justify="left", anchor="nw")
        self.action_label.pack(fill="x", pady=(0, 8))

        # The ring class comes from which mouse button drew the box, not
        # from a mode - this row is a legend, not a control (docs/LABELING.md).
        # Skipped entirely in review mode: LMB/RMB do nothing there.
        cls_row = tk.Frame(side, bg=_BG)
        cls_row.pack(fill="x", pady=(0, 2))
        if not self._review_only:
            for label, cls in (("LMB = current", CURRENT), ("RMB = next", NEXT)):
                tk.Label(cls_row, text=label, font=("monospace", 9), fg=CLASS_COLORS[cls],
                         bg=_BG).pack(side="left", padx=(0, 10))
        self.show_boxes_var = tk.BooleanVar(value=True)
        tk.Checkbutton(cls_row, text="show [Tab]", variable=self.show_boxes_var,
                        command=self._refresh_gt_overlay, font=("monospace", 9), fg=_FG_DIM,
                        bg=_BG, activebackground=_BG, activeforeground=_FG,
                        selectcolor="#1a1a22", highlightthickness=0, bd=0).pack(side="left")

        self.prompt = ClassPrompt(side, self.frame.winfo_toplevel())

        self.label_status = tk.Label(side, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                                      justify="left", anchor="nw", wraplength=250)
        if self._review_only:
            self.label_status.configure(
                text="REVIEW MODE - read-only, walking labeled frames only. "
                     "space/Play auto-advances through them, </-> step one at a time"
            )
        else:
            self.label_status.configure(
                text="2 opposite corners per box - LMB current, RMB next. "
                     "'n' = no ring visible, 'u' = undo last box / clear frame, "
                     "'r' = mark a course-route ring pass, 'R' = unmark nearest"
            )
        self.label_status.pack(fill="x")

        bottom = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        bottom.grid(row=2, column=0, sticky="ew")
        self.play_btn = tk.Button(bottom, text="Play [space]", command=self.toggle_play,
                                   bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.play_btn.pack(side="left")
        self.speed_mult = tk.DoubleVar(value=_DEFAULT_SPEED)
        self.speed_label = tk.Label(bottom, font=("monospace", 9), fg=_FG_DIM, bg=_BG, width=6)
        self.speed_label.pack(side="left")
        ttk.Scale(bottom, from_=0.1, to=4.0, orient="horizontal", length=100,
                  variable=self.speed_mult,
                  command=lambda _v: self._update_speed_label()).pack(side="left", padx=(2, 8))
        self._update_speed_label()
        # always the full 0..n-1 range, review mode included - the color
        # strip only means something if position on it tracks real episode
        # progress; `_on_timeline_seek` snaps a click to the nearest
        # labeled frame in review mode instead of compressing the range
        self.timeline_bar = TimelineBar(bottom, n=self.n, on_seek=self._on_timeline_seek)
        self.timeline_bar.pack(side="left", fill="x", expand=True, padx=8)
        with phase("timeline: _refresh_timeline_bar_data"):
            self._refresh_timeline_bar_data()

        self._avg_fps = self._compute_avg_fps()
        self._base_delay_ms = 1000.0 / self._avg_fps

        self._root = self.frame.winfo_toplevel()
        self._root.bind("<Left>", lambda _e: self.step(-1))
        self._root.bind("<Right>", lambda _e: self.step(1))
        self._root.bind("[", lambda _e: self.step_raw(-1))
        self._root.bind("]", lambda _e: self.step_raw(1))
        self._root.bind("<space>", lambda _e: self.toggle_play())
        self._root.bind("<Tab>", self._on_key_toggle_boxes)
        if not self._review_only:
            self._root.bind("n", self._on_key_none)
            self._root.bind("u", self._on_key_clear)
            self._root.bind("c", self._on_key_trim)
            # ring marking is a WRITE, so review mode gates it exactly the
            # way it gates n/u/c
            self._root.bind("r", self._on_key_mark_ring)
            self._root.bind("R", self._on_key_unmark_ring)
        with phase("timeline: route marks"):
            self._rebuild_route_rows()

        with phase("timeline: start _poll loop"):
            self._poll()
        with phase("timeline: first _render", "(decodes + shows the first frame)"):
            self._render(self.idx)
        log("timeline: __init__ finished")

    def destroy(self) -> None:
        """Called by `ViewerApp._swap()` when navigating away - never call
        this from within the screen's own "< Back" handler too, or the
        app's swap would destroy an already-destroyed Tk frame."""
        self.prompt.destroy()
        self.playing = False
        if self._play_job is not None:
            self._root.after_cancel(self._play_job)
        if self._fade_job is not None:
            self._root.after_cancel(self._fade_job)
        if self._poll_job is not None:
            self._root.after_cancel(self._poll_job)
        self._root.unbind("<Left>")
        self._root.unbind("<Right>")
        self._root.unbind("[")
        self._root.unbind("]")
        self._root.unbind("<space>")
        self._root.unbind("n")
        self._root.unbind("u")
        self._root.unbind("c")
        self._root.unbind("r")
        self._root.unbind("R")
        self._root.unbind("<Tab>")
        self.frame.destroy()

    # -- ground truth -----------------------------------------------------------

    def _load_gt(self) -> None:
        """frame_idx -> the frame's box list (schema v2). A frame present
        with `[]` was labelled "no ring visible"; a frame absent from the
        dict was never labelled - the overlay draws nothing either way, but
        `_on_key_clear` distinguishes them."""
        episode_str = str(self.episode_dir)
        self.gt_boxes: dict[int, list[dict]] = {}
        for lbl in load_labels(self.labels_path):
            if lbl["episode"] == episode_str:
                self.gt_boxes[lbl["frame_idx"]] = lbl["boxes"]

    def _refresh_timeline_bar_data(self) -> None:
        """Feeds `self.timeline_bar` its two color layers, and loads
        `self._policy_log` for `_redraw_comparison_arrows` - called once at
        construction and again after `_reload_episode` (trim changes both
        the frame count and which indices are labeled). Cheap enough to
        call outright rather than caching: it only runs on those two
        occasions, never per-frame.

        Note: trim only rewrites `frames.bin`/`ticks.jsonl`/labels, not
        `policy.jsonl` - trimming a policy recording would leave this log's
        `frame_idx`es pointing at the pre-trim frames. Not fixed here;
        trim's real use case (trimming intro/outro off a human
        demonstration) doesn't hit it."""
        boxed = frozenset(idx for idx, boxes in self.gt_boxes.items() if boxes)
        labelled_empty = frozenset(idx for idx, boxes in self.gt_boxes.items() if not boxes)
        self.timeline_bar.set_labels(boxed, labelled_empty)
        # Only a pruned episode passes ranges; a dense one passes none and
        # the bar keeps its original two-strip layout.
        self.timeline_bar.set_stored(stored_ranges(self._stored) if self.sparse else ())
        self._policy_log = load_policy_log(self.episode_dir)
        self.timeline_bar.set_takeover(
            frozenset(idx for idx, row in (self._policy_log or {}).items()
                     if row.get("takeover")))

    def _refresh_gt_overlay(self) -> None:
        """Saved boxes plus the one being classified, tinted by class:
        left half = occlusion, right half = traversability."""
        if not self.show_boxes_var.get():
            self.canvas.set_gt_boxes([])
            return
        entries = [box_overlay(b["bbox"], b.get("cls", CURRENT), b.get("occlusion"),
                               b.get("traversable"))
                   for b in self.gt_boxes.get(self.idx, [])]
        if self._pending_box is not None:
            p = self._pending_box
            entries.append(box_overlay(p["bbox"], p["cls"], p.get("occlusion"),
                                        p.get("traversable")))
        self.canvas.set_gt_boxes(entries)

    def _on_key_toggle_boxes(self, _event=None) -> str:
        self.show_boxes_var.set(not self.show_boxes_var.get())
        self._refresh_gt_overlay()
        return "break"      # Tab would otherwise move focus

    # -- detector -----------------------------------------------------------------

    def _apply_detector(self) -> None:
        try:
            config = self.detector_panel.get_config()
        except ValueError as exc:
            self.detector_status.configure(text=str(exc), fg=_FAIL)
            return
        try:
            fallback_config = self.fallback_panel.get_config()
        except ValueError as exc:
            self.detector_status.configure(text=f"fallback: {exc}", fg=_FAIL)
            return
        self.detector_status.configure(text="loading ...", fg=_FG_DIM)
        # remembered on APPLY, not per keystroke: a half-typed ref must not
        # become next session's detector
        self.detector_panel.remember()
        self.fallback_panel.remember()

        def worker() -> None:
            try:
                detector = build_detector(config)
                # a "none" primary means "no detector" (existing semantics,
                # unlike LiveControlApp which requires a real primary) -
                # a fallback is meaningless without something to fall back
                # from, so it's only wrapped in when there's a primary.
                if detector is not None and fallback_config["kind"] != "none":
                    detector = FallbackDetector(detector, build_detector(fallback_config))
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("detector_error", str(exc)))
                return
            label = config_label(config)
            if detector is not None and fallback_config["kind"] != "none":
                label = f"{label}+fallback={config_label(fallback_config)}"
            self._q.put(("detector_ready", (detector, label)))

        threading.Thread(target=worker, daemon=True).start()

    # -- playback prefetch ----------------------------------------------------
    #
    # Async detector work is requested one frame at a time, at most one job
    # in flight per detector/pipeline, and the newest wanted frame wins. That
    # keeps scrubbing responsive, but on its own it can only ever show a
    # result computed for a frame that is already gone. The two helpers below
    # aim the request at a frame *ahead* of the display while playing, by
    # however many frames that detector's own measured cost covers, so the
    # result lands in `_perception_cache` before playback reaches it.

    def _frame_delay_ms(self) -> float:
        """Wall time one playback frame is meant to occupy, speed included."""
        return self._base_delay_ms / max(0.05, float(self.speed_mult.get()))

    def _lead_frames(self, ms: float | None) -> int:
        """How far ahead to run something that costs `ms` per frame.

        Zero while paused or scrubbing - there is no "ahead" then, and the
        frame on screen is the only one worth computing. `+ 1` covers the
        drain/redraw the result still has to go through after it finishes.
        """
        if not self.playing or not ms:
            return 0
        delay = self._frame_delay_ms()
        if delay <= 0:
            return 0
        return max(1, min(_MAX_LEAD_FRAMES, int(ms / delay) + 1))

    def _lead_target(self, idx: int, ms: float | None) -> int:
        """`idx` advanced by `_lead_frames`, in whatever units playback
        actually steps in - raw frames normally, positions in
        `_labeled_idxs` in review mode, where `_play_tick` skips
        everything unlabeled and a raw +N would prefetch frames playback
        never visits."""
        lead = self._lead_frames(ms)
        if lead == 0:
            return idx
        nav = self._nav()
        if nav is None:
            return max(0, min(self.n - 1, idx + lead))
        idxs, pos_of = nav
        pos = pos_of.get(idx, 0)
        return idxs[min(len(idxs) - 1, pos + lead)]

    def _note_detect_ms(self, ms: float) -> None:
        """Called from the detection worker thread - one float assignment,
        no lock needed, and a stale read only mis-sizes the next prefetch."""
        prev = self._detect_ms
        self._detect_ms = ms if prev is None else prev + _LATENCY_ALPHA * (ms - prev)

    def _request_detection(self, idx: int) -> None:
        """Called on every `_render()`, including every frame during
        playback (space) - not debounced against a pause, since a pause
        never happens while playing and the original 150ms-after-idle
        debounce meant live prediction during playback never fired at all
        (playback re-renders faster than the debounce window, so it kept
        getting cancelled and rescheduled forever). Instead: at most one
        detection in flight at a time: if none is running, launch one for
        the wanted frame now; if one's already running, just remember the
        wanted frame - when the in-flight job finishes, `_poll()` chases
        whatever's newest at that point. This self-throttles to whatever
        the detector can actually keep up with (every frame for a fast
        one, only the latest frame for a slow one) without an arbitrary
        timeout to tune.

        The wanted frame is `idx` while paused and `idx + lead` while
        playing (see `_lead_target`); the canvas is redrawn from the cache
        every time, so what is on screen is the detection for the frame on
        screen whenever the prefetch landed one."""
        if self._detector is None:
            self.canvas.set_pred(None)
            return
        self._draw_pred()
        want = self._lead_target(idx, self._detect_ms)
        # A pruned tick has no pixels. While playing, the lead routinely
        # crosses out of a stored island, so this fires often on a pruned
        # episode - and launching there would raise inside the worker.
        if not has_frame(self.frames, want):
            return
        if (self._detector_epoch, want) in self._perception_cache:
            return
        self._latest_wanted_idx = want
        if self._detect_in_flight:
            return
        self._launch_detection(want)

    def _chase_detection(self) -> None:
        """Start the newest wanted frame once the in-flight job has landed.

        Deliberately not `_request_detection`, which would apply the
        playback lead a second time to an index that already carries it.
        """
        want = self._latest_wanted_idx
        if want is None or self._detect_in_flight or self._detector is None:
            return
        if not has_frame(self.frames, want):
            return                      # pruned tick: no pixels to detect on
        if (self._detector_epoch, want) in self._perception_cache:
            return
        self._launch_detection(want)

    def _launch_detection(self, idx: int) -> None:
        if not has_frame(self.frames, idx):
            return                      # no pixels to detect on (pruned tick)
        self._detect_in_flight = True
        key = (self._detector_epoch, idx)
        detector = self._detector
        tick = self.ticks[idx]
        image = self.frames[idx]

        def worker() -> None:
            t0 = perf_counter()
            try:
                perception = detector.detect(
                    Frame(seq=tick.seq, t_capture=tick.t_tick, image=image, telem=tick.telem))
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("detect_error", key, str(exc)))
                return
            self._note_detect_ms((perf_counter() - t0) * 1000.0)
            self._q.put(("detect_done", key, perception))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_perception(self, key: tuple[int, int], perception) -> None:
        """Caches the result and redraws. Results from a since-replaced
        detector (`key[0] != self._detector_epoch`) are never shown."""
        self._perception_cache[key] = perception
        if key[0] != self._detector_epoch:
            return
        self._latest_perception = (key[0], perception)
        self._draw_pred()

    def _draw_pred(self) -> None:
        """Draws the detection for the frame that is actually on screen.

        The exact-frame result is preferred and, with the playback
        prefetch above, is normally there. The fallback - the newest
        same-epoch result, from whatever frame - is what the old code did
        unconditionally, and it exists for the case that fix cannot cover:
        a detector slower than the frame interval genuinely has no result
        for most frames, and showing a slightly-off position beats showing
        nothing (that blank overlay was the 2026-08-17 bug: an exact-frame
        check with no prefetch discarded all 44 detections of a 5 s
        playback burst). It also covers the moment after a slider jump,
        until the next result lands.
        """
        perception = self._perception_cache.get((self._detector_epoch, self.idx))
        if not has_frame(self.frames, self.idx):
            # A pruned tick has no pixels, so it has no detection either. The
            # stale-result fallback below would draw a ring measured on
            # ANOTHER tick's frame over a placeholder - the wrong-frame
            # failure this module exists to avoid.
            self.canvas.set_pred(None)
            return
        if perception is None:
            latest = self._latest_perception
            if latest is None or latest[0] != self._detector_epoch:
                return
            perception = latest[1]
        if perception.target_uv is not None:
            self.canvas.set_pred(perception.target_uv, perception.target_scale)
        else:
            self.canvas.set_pred(None)

    # -- T2: recorded-vs-predicted comparison pipelines ------------------------

    def _browse_policy_weights(self) -> None:
        path = filedialog.askopenfilename(initialdir=str(kind_dir("policy", self.stage)),
                                           filetypes=[("policy checkpoint", "*.pt")])
        if path:
            self._cmp_policy_weights_var.set(path)

    def _add_comparison(self) -> None:
        kind = self._cmp_kind_var.get()
        color = next_color(len(self._comparisons))
        cmp_id = self._next_cmp_id
        config = fallback_config = None
        k_p = k_lead = 0.0
        weights_path = None

        if kind == "pursuit":
            try:
                config = self.detector_panel.get_config()
                fallback_config = self.fallback_panel.get_config()
                k_p = float(self._cmp_kp_var.get())
                k_lead = float(self._cmp_klead_var.get())
            except ValueError as exc:
                self._cmp_status.configure(text=str(exc), fg=_FAIL)
                return
            if config["kind"] == "none":
                self._cmp_status.configure(
                    text="pursuit comparison needs a real detector (set it in the panel above)",
                    fg=_FAIL)
                return
            name = config["kind"]
            if fallback_config["kind"] != "none":
                name = f"{name}+{fallback_config['kind']}"
        else:
            weights_str = self._cmp_policy_weights_var.get().strip()
            if not weights_str:
                self._cmp_status.configure(text="policy weights path required", fg=_FAIL)
                return
            weights_path = Path(weights_str)
            name = f"policy:{weights_path.stem}"

        self._next_cmp_id += 1
        self._cmp_status.configure(text=f"building {name} ...", fg=_FG_DIM)

        def worker() -> None:
            try:
                if kind == "pursuit":
                    detector = build_detector(config)
                    if fallback_config["kind"] != "none":
                        detector = FallbackDetector(detector, build_detector(fallback_config))
                    pipeline = PursuitPipeline(id=cmp_id, name=name, color=color,
                                               detector=detector, k_p=k_p, k_lead=k_lead)
                else:
                    pipeline = PolicyPipeline(id=cmp_id, name=name, color=color,
                                              weights_path=weights_path)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("comparison_build_error", cmp_id, name, str(exc)))
                return
            self._q.put(("comparison_ready", cmp_id, pipeline))

        threading.Thread(target=worker, daemon=True).start()

    def _pipeline_by_id(self, cmp_id: int) -> PursuitPipeline | PolicyPipeline | None:
        return next((p for p in self._comparisons if p.id == cmp_id), None)

    def _add_comparison_row(self, pipeline) -> None:
        row = tk.Frame(self._cmp_rows_frame, bg=_BG)
        row.pack(fill="x", pady=1)
        swatch = tk.Button(row, text="●", font=("monospace", 10, "bold"),
                           fg=pipeline.color, bg=_BG, activebackground=_BG,
                           activeforeground=pipeline.color, bd=0,
                           highlightthickness=0, width=2)

        def _pick_color(*_a, pipeline=pipeline, swatch=swatch) -> None:
            chosen = colorchooser.askcolor(color=pipeline.color,
                                           title=f"colour for {pipeline.name}")[1]
            if chosen:
                pipeline.color = chosen
                swatch.configure(fg=chosen, activeforeground=chosen)
                self._redraw_rich_detections()

        swatch.configure(command=_pick_color)
        swatch.pack(side="left")
        text = tk.Frame(head, bg=_BG)
        text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=pipeline.name, font=("monospace", 9), fg=_FG, bg=_BG,
                 anchor="w").pack(fill="x")
        tk.Label(text, text=getattr(pipeline, "args", ""), font=("monospace", 7), fg=_FG_DIM,
                 bg=_BG, anchor="w", wraplength=190, justify="left").pack(fill="x")
        stat = tk.Label(text, text="", font=("monospace", 7), fg=_FG_DIM, bg=_BG, anchor="w")
        stat.pack(fill="x")
        self._rich_stat_labels[pipeline.id] = stat
        tk.Button(row, text="x", command=lambda: self._remove_comparison(pipeline.id, row),
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48", width=2).pack(side="right")
        self._cmp_rows[pipeline.id] = row

    def _remove_comparison(self, cmp_id: int, row: tk.Frame) -> None:
        self._comparisons = [p for p in self._comparisons if p.id != cmp_id]
        self._cmp_cache = {k: v for k, v in self._cmp_cache.items() if k[0] != cmp_id}
        self._cmp_shown.pop(cmp_id, None)
        self._cmp_dots.pop(cmp_id, None)
        self._cmp_wanted.pop(cmp_id, None)
        self._cmp_in_flight.discard(cmp_id)
        self._cmp_rows.pop(cmp_id, None)
        row.destroy()
        self._redraw_comparison_arrows()

    def _request_comparisons(self, idx: int) -> None:
        for pipeline in self._comparisons:
            self._request_comparison(pipeline, idx)

    def _request_comparison(self, pipeline, idx: int) -> None:
        """Mirrors `_request_detection`, generalized to N independently
        self-throttled pipelines (one in-flight job per pipeline id, not
        one globally) instead of a single detector."""
        key = (pipeline.id, idx)
        if key in self._cmp_cache:
            self._apply_comparison(pipeline.id, self._cmp_cache[key])
            return
        # A feature-only pipeline needs no pixels and stays useful across a
        # pruned episode; one that reads frames is skipped on a pruned tick.
        if getattr(pipeline, "needs_frame", True) and not has_frame(self.frames, idx):
            return
        self._cmp_wanted[pipeline.id] = idx
        if pipeline.id in self._cmp_in_flight:
            return
        self._launch_comparison(pipeline, idx)

    def _launch_comparison(self, pipeline, idx: int) -> None:
        # A feature-only pipeline needs no pixels and stays useful across a
        # pruned episode; one that reads frames is skipped on a pruned tick
        # rather than failing inside the worker once per frame.
        if getattr(pipeline, "needs_frame", True) and not has_frame(self.frames, idx):
            return
        self._cmp_in_flight.add(pipeline.id)
        key = (pipeline.id, idx)
        episode_dir, ticks, frames = self.episode_dir, self.ticks, self.frames

        def worker() -> None:
            try:
                result = pipeline.predict(episode_dir, ticks, frames, idx)
                # same worker, same frame: reading the dots here guarantees
                # they describe the prediction drawn beside them rather than
                # whatever frame the UI has scrubbed to by the time it lands
                dots = (pipeline.decision_dots(episode_dir, ticks, idx)
                        if hasattr(pipeline, "decision_dots") else [])
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("comparison_error", key, pipeline.id, str(exc)))
                return
            self._q.put(("comparison_done", key, pipeline.id, (result, dots)))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_comparison(self, cmp_id: int, result: tuple[float, float] | None) -> None:
        """Same lag-tolerant philosophy as `_apply_perception`: shows the
        latest result from this pipeline whenever it arrives, not gated on
        it matching the currently displayed frame exactly."""
        # the worker always sends (prediction, dots); the error path sends
        # a bare None. Those are the only two shapes, so unpack totally
        # rather than sniffing the value.
        result, dots = (None, []) if result is None else result
        self._cmp_shown[cmp_id] = result
        self._cmp_dots[cmp_id] = dots
        self._redraw_comparison_arrows()

    def _redraw_comparison_arrows(self) -> None:
        policy_row = (self._policy_log or {}).get(self.idx)
        is_takeover = bool(policy_row and policy_row.get("takeover"))
        recorded_color = _TAKEOVER_RECORDED if is_takeover else _FAIL
        arrows = [("recorded", *recorded_deg_s(self.ticks, self.idx), recorded_color)]
        if policy_row is not None:
            pred_dyaw, pred_dpitch = policy_row.get("predicted_deg_s", (0.0, 0.0))
            label = "predicted (not inserted)" if is_takeover else "predicted"
            arrows.append((label, pred_dyaw, pred_dpitch, _PREDICTED))
        for pipeline in self._comparisons:
            result = self._cmp_shown.get(pipeline.id)
            if result is not None:
                arrows.append((pipeline.name, result[0], result[1], pipeline.color))
        self.canvas.set_comparison_arrows(arrows)
        dots = [d for pipeline in self._comparisons
                for d in self._cmp_dots.get(pipeline.id, [])]
        self.canvas.set_decision_dots(dots)

    # -- round 2: raw multi-detection ("eyeball everything") display -----------

    def _add_rich_detection(self) -> None:
        try:
            config = self.showcase_panel.get_config()
        except ValueError as exc:
            self._rich_status.configure(text=str(exc), fg=_FAIL)
            return
        kind = config["kind"]
        if kind not in ("yolo", "dino", "trained", "v2"):
            # `source` was undefined here until 2026-08-25, so this branch
            # raised NameError instead of showing its message
            self._rich_status.configure(
                text=f"showcase panel is {kind!r} - needs yolo/dino/trained/v2",
                fg=_FAIL)
            return
        try:
            threshold = float(self._rich_threshold_var.get())
        except ValueError:
            self._rich_status.configure(text="threshold must be a number", fg=_FAIL)
            return
        try:
            dedupe_ios = float(self._rich_dedupe_ios_var.get()) if self._rich_dedupe_var.get() else 0.0
        except ValueError:
            self._rich_status.configure(text="de-dupe IoS must be a number", fg=_FAIL)
            return

        color = next_color(len(self._rich_pipelines))
        rich_id = self._next_rich_id
        self._next_rich_id += 1
        # v2 renders its DECISION - every candidate for both classes, winner
        # marked - which is the thing the single-target Detector protocol
        # cannot show
        mode = ("decision" if kind == "v2"
                else "boxes" if kind == "yolo" else "patch-scores")
        # the full arguments, rendered on the row - two showcases of the same
        # kind differ only in their arguments, so the name has to carry them
        name = f"{kind}:{mode}"
        # `config_models` rather than a `weights_path` lookup: a v2 config
        # carries two refs and no single weights path, so the row used to
        # name no model at all - on the one kind where two generations look
        # identical on screen.
        models = config_models(config)
        args = [models] if models else []
        args += [f"{k}={v:g}" for k, v in sorted(config.items())
                 if isinstance(v, (int, float)) and not isinstance(v, bool)]
        args.append(f"disp={threshold:g}")
        if dedupe_ios:
            args.append(f"dd={dedupe_ios:g}")
        arg_text = " ".join(args)
        self._rich_status.configure(text=f"building {name} ...", fg=_FG_DIM)

        def worker() -> None:
            try:
                if mode == "decision":
                    # `build_perceiver`, NOT a second construction here. The
                    # copy that stood in this spot until 2026-08-26 ignored
                    # the configured weights entirely and always loaded
                    # `yolo/yolo_2class.pt` + `heads/dino_head_{cls}.pt`, so
                    # a showcase could draw one detector's candidates while
                    # `decision` reported another's verdict - with nothing on
                    # screen saying they were different models.
                    perceiver = build_perceiver(config)
                    pipeline = DecisionPipeline(id=rich_id, name=name,
                                                color=color, perceiver=perceiver)
                    # `threshold` is a YOLO-confidence default (0.1); v2's
                    # filter is over the DECISION SCORE, a different scale
                    # entirely, and 0.1 hid every candidate on any frame whose
                    # ring was small or distant. Start at 0 - show what the
                    # rule actually weighed - and let the entry raise it.
                    pipeline.display_min_conf = 0.0
                else:
                    detector = build_detector(config)
                    if mode == "boxes":
                        # compute floor always covers at least the requested
                        # display threshold - see BoxesPipeline.display_min_conf
                        pipeline = BoxesPipeline(
                            id=rich_id, name=name, color=color, detector=detector,
                            conf_floor=min(YOLO_DISPLAY_FLOOR, threshold))
                        pipeline.display_min_conf = threshold
                        pipeline.display_dedupe_ios = dedupe_ios
                    else:
                        pipeline = ScoreGridPipeline(
                            id=rich_id, name=name, color=color,
                            detector=detector, display_threshold=threshold)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("rich_build_error", rich_id, name, str(exc)))
                return
            pipeline.args = arg_text
            self._q.put(("rich_ready", rich_id, pipeline))

        threading.Thread(target=worker, daemon=True).start()

    def _rich_pipeline_by_id(self, rich_id: int) -> BoxesPipeline | ScoreGridPipeline | None:
        return next((p for p in self._rich_pipelines if p.id == rich_id), None)

    def _add_rich_row(self, pipeline) -> None:
        row = tk.Frame(self._rich_rows_frame, bg=_BG)
        row.pack(fill="x", pady=1)
        # head = identity + remove; ctl = every control, on its own line(s).
        # Packing all of it side-by-side overflowed the ~200px panel and
        # silently clipped the rightmost checkboxes (2026-08-25).
        head = tk.Frame(row, bg=_BG)
        head.pack(fill="x")
        ctl = tk.Frame(row, bg=_BG)
        ctl.pack(fill="x")
        swatch = tk.Button(head, text="●", font=("monospace", 10, "bold"),
                           fg=pipeline.color, bg=_BG, activebackground=_BG,
                           activeforeground=pipeline.color, bd=0,
                           highlightthickness=0, width=2)

        def _pick_color(*_a, pipeline=pipeline, swatch=swatch) -> None:
            chosen = colorchooser.askcolor(color=pipeline.color,
                                           title=f"colour for {pipeline.name}")[1]
            if chosen:
                pipeline.color = chosen
                swatch.configure(fg=chosen, activeforeground=chosen)
                self._redraw_rich_detections()

        swatch.configure(command=_pick_color)
        swatch.pack(side="left")
        text = tk.Frame(head, bg=_BG)
        text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=pipeline.name, font=("monospace", 9), fg=_FG, bg=_BG,
                 anchor="w").pack(fill="x")
        tk.Label(text, text=getattr(pipeline, "args", ""), font=("monospace", 7), fg=_FG_DIM,
                 bg=_BG, anchor="w", wraplength=190, justify="left").pack(fill="x")
        stat = tk.Label(text, text="", font=("monospace", 7), fg=_FG_DIM, bg=_BG, anchor="w")
        stat.pack(fill="x")
        self._rich_stat_labels[pipeline.id] = stat

        current = pipeline.display_min_conf if pipeline.mode == "boxes" \
            else pipeline.display_threshold
        thr_var = tk.StringVar(value=str(current))

        def _on_thr_change(*_args, pipeline=pipeline, thr_var=thr_var) -> None:
            try:
                value = float(thr_var.get())
            except ValueError:
                return  # mid-edit, not a real value yet - ignore until it parses
            if pipeline.mode == "boxes":
                pipeline.display_min_conf = value
            else:
                pipeline.display_threshold = value
            self._redraw_rich_detections()

        thr_var.trace_add("write", _on_thr_change)
        tk.Label(ctl, text="disp", font=("monospace", 7), fg=_FG_DIM,
                 bg=_BG).pack(side="left")
        tk.Entry(ctl, textvariable=thr_var, width=5, bg="#1a1a22", fg=_FG,
                 insertbackground=_FG).pack(side="left", padx=(0, 4))

        if isinstance(pipeline, DecisionPipeline):
            btns: dict[str, tk.Button] = {}
            # v2 gets per-class visibility instead of dd/cull: de-duplication
            # and the coherence cull are exactly the pre-filters v2 exists
            # without, so offering them here would suggest they apply
            def _mk(label: str, store: dict, key: str, initial: bool):
                var = tk.BooleanVar(value=initial)

                def _on(*_a, store=store, key=key, var=var) -> None:
                    store[key] = var.get()
                    self._redraw_rich_detections()

                var.trace_add("write", _on)
                tk.Checkbutton(ctl, text=label, variable=var,
                               font=("monospace", 7), fg=_FG_DIM, bg=_BG,
                               activebackground=_BG, activeforeground=_FG,
                               selectcolor="#1a1a22", highlightthickness=0,
                               bd=0).pack(side="left")
                return var

            # b = candidate boxes, r = the chosen ring, p = patch scores;
            # c/n = current/next. Independent so every combination is
            # reachable - ring-only is the uncluttered view, boxes-only shows
            # what was weighed, both shows the choice in context.
            # Decision knobs, NOT display filters: they change what the rule
            # chooses. Re-running select() on the cached observation costs
            # ~1ms, so they behave like display controls while actually
            # moving the decision - which is the point of keeping stage 2 raw.
            def _knob(label: str, field: str, initial: float, width: int = 4):
                var = tk.StringVar(value=f"{initial:g}")

                def _on(*_a, field=field, var=var, pipeline=pipeline) -> None:
                    try:
                        value = float(var.get())
                    except ValueError:
                        return          # mid-edit
                    pipeline.perceiver.params = replace(
                        pipeline.perceiver.params, **{field: value})
                    boxes = pipeline.reselect()
                    # the knob moved the decision rule, so every cached
                    # result for this pipeline was selected under the old
                    # one - keeping them would show stale choices the
                    # moment the frame is revisited
                    self._rich_cache = {k: v for k, v in self._rich_cache.items()
                                        if k[0] != pipeline.id}
                    if boxes or pipeline.last_observation is not None:
                        self._rich_latest[pipeline.id] = boxes
                    self._redraw_rich_detections()

                var.trace_add("write", _on)
                tk.Label(ctl, text=label, font=("monospace", 7), fg=_FG_DIM,
                         bg=_BG).pack(side="left")
                tk.Entry(ctl, textvariable=var, width=width, bg="#1a1a22",
                         fg=_FG, insertbackground=_FG).pack(side="left",
                                                            padx=(0, 3))
                return var

            for cls in ("current", "next"):
                def _pick_cls(*_a, cls=cls, pipeline=pipeline) -> None:
                    chosen = colorchooser.askcolor(
                        color=pipeline.class_colors[cls],
                        title=f"{pipeline.name}: {cls}")[1]
                    if chosen:
                        pipeline.class_colors[cls] = chosen
                        btns[cls].configure(fg=chosen, activeforeground=chosen)
                        self._redraw_rich_detections()

                b = tk.Button(ctl, text="●" + cls[0], font=("monospace", 8, "bold"),
                              fg=pipeline.class_colors[cls], bg=_BG,
                              activebackground=_BG, bd=0, highlightthickness=0,
                              command=_pick_cls)
                b.pack(side="left", padx=(0, 2))
                btns[cls] = b

            self._rich_vars.setdefault(pipeline.id, []).extend([
                _knob("y", "yolo_min_conf", pipeline.perceiver.params.yolo_min_conf),
                _knob("p", "patch_min_score", pipeline.perceiver.params.patch_min_score),
            ])
            self._rich_vars[pipeline.id].extend([
                _mk("bc", pipeline.show_boxes, "current", True),
                _mk("bn", pipeline.show_boxes, "next", True),
                _mk("rc", pipeline.show_rings, "current", True),
                _mk("rn", pipeline.show_rings, "next", True),
                _mk("pc", pipeline.show_patches, "current", False),
                _mk("pn", pipeline.show_patches, "next", False),
            ])
        elif pipeline.mode == "boxes":
            # live A/B: de-duplication is a display-time transform over the
            # already-computed box list, so this toggles with no recompute
            dd_var = tk.BooleanVar(value=pipeline.display_dedupe_ios > 0)
            ios = pipeline.display_dedupe_ios or DEFAULT_IOS_THRESHOLD

            def _on_dd(*_a, pipeline=pipeline, dd_var=dd_var, ios=ios) -> None:
                pipeline.display_dedupe_ios = ios if dd_var.get() else 0.0
                self._redraw_rich_detections()

            dd_var.trace_add("write", _on_dd)
            tk.Checkbutton(ctl, text="dd", variable=dd_var, font=("monospace", 8), fg=_FG_DIM,
                            bg=_BG, activebackground=_BG, activeforeground=_FG,
                            selectcolor="#1a1a22", highlightthickness=0, bd=0).pack(
                side="left", padx=(0, 4))

            # same deal for the coherence pass: a display-time transform, so
            # the raw and culled views of one frame toggle with no GPU work
            # between them. That A/B is the check that matters - it is how
            # you see a rule eating a real ring, which no aggregate shows.
            # Selector is the measured default (`area`); the viewer has no
            # DINOv2 grids loaded, so the head-arbitrated selectors are a
            # `measure_class_confusion.py` question, not a viewer one.
            cull_var = tk.BooleanVar(value=pipeline.display_coherence is not None)

            def _on_cull(*_a, pipeline=pipeline, cull_var=cull_var) -> None:
                pipeline.display_coherence = CoherenceConfig() if cull_var.get() else None
                self._redraw_rich_detections()

            cull_var.trace_add("write", _on_cull)
            tk.Checkbutton(ctl, text="cull", variable=cull_var, font=("monospace", 8),
                            fg=_FG_DIM, bg=_BG, activebackground=_BG, activeforeground=_FG,
                            selectcolor="#1a1a22", highlightthickness=0, bd=0).pack(
                side="left", padx=(0, 4))

        tk.Button(head, text="x", command=lambda: self._remove_rich(pipeline.id, row),
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48",
                  width=2).pack(side="right")
        self._rich_rows[pipeline.id] = row

    def _remove_rich(self, rich_id: int, row: tk.Frame) -> None:
        self._rich_pipelines = [p for p in self._rich_pipelines if p.id != rich_id]
        self._rich_cache = {k: v for k, v in self._rich_cache.items() if k[0] != rich_id}
        self._rich_latest.pop(rich_id, None)
        self._rich_wanted.pop(rich_id, None)
        self._rich_in_flight.discard(rich_id)
        self._rich_rows.pop(rich_id, None)
        self._rich_stat_labels.pop(rich_id, None)
        row.destroy()
        self._redraw_rich_detections()

    def _request_rich_all(self, idx: int) -> None:
        for pipeline in self._rich_pipelines:
            self._request_rich(pipeline, idx)
        if self._rich_pipelines:
            self._redraw_rich_detections()

    def _request_rich(self, pipeline, idx: int) -> None:
        """Mirrors `_request_detection`, per pipeline: one job in flight
        each, prefetched by that pipeline's own measured cost while
        playing. Does NOT redraw - the caller does, once, after asking
        every pipeline (a redraw per pipeline per frame is the same
        picture drawn N times over during playback)."""
        want = self._lead_target(idx, getattr(pipeline, "last_ms", None))
        if not has_frame(self.frames, want):
            return
        if (pipeline.id, want) in self._rich_cache:
            return
        self._rich_wanted[pipeline.id] = want
        if pipeline.id in self._rich_in_flight:
            return
        self._launch_rich(pipeline, want)

    def _launch_rich(self, pipeline, idx: int) -> None:
        if not has_frame(self.frames, idx):
            return
        self._rich_in_flight.add(pipeline.id)
        key = (pipeline.id, idx)
        episode_dir, ticks, frames = self.episode_dir, self.ticks, self.frames

        def worker() -> None:
            try:
                result = pipeline.compute(episode_dir, ticks, frames, idx)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("rich_error", key, pipeline.id, str(exc)))
                return
            self._q.put(("rich_done", key, pipeline.id, result))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_rich(self, rich_id: int, result) -> None:
        self._rich_latest[rich_id] = result
        self._redraw_rich_detections()

    def _rich_display_result(self, pipeline):
        """What to draw for the frame on screen: this pipeline's result
        for that exact frame when the prefetch produced one, else its
        newest result from any frame. Same rule as `_draw_pred`, and the
        fallback is there for the same reason."""
        key = (pipeline.id, self.idx)
        if key in self._rich_cache:
            return self._rich_cache[key]
        return self._rich_latest.get(pipeline.id)

    def _rich_stats(self, pipeline, shown) -> str:
        """Per-showcase readout: inference cost, and agreement with the
        frame's ground truth where there is any.

        Both are cheap and both answer questions that otherwise need a
        separate exercise - "is this flyable" and "does it match what I
        labelled" - while the frames are already on screen."""
        parts = []
        ms = getattr(pipeline, "last_ms", None)
        if ms is not None:
            parts.append(f"{ms:.0f}ms")
        if pipeline.mode == "boxes":
            parts.append(f"{len(shown)} box" + ("es" if len(shown) != 1 else ""))
            gt = {b.get("cls", CURRENT): b["bbox"] for b in self.gt_boxes.get(self.idx, [])}
            ious = []
            for box in shown:
                truth = gt.get(DETECTOR_CLASS_ALIASES.get(box.cls, CURRENT))
                if truth is not None:
                    ious.append(box_iou([box.u - box.w_norm / 2, box.v - box.h_norm / 2,
                                          box.u + box.w_norm / 2, box.v + box.h_norm / 2], truth))
            if ious:
                parts.append(f"IoU {max(ious):.2f}")
        return "  ".join(parts)

    def _redraw_rich_detections(self) -> None:
        entries = []
        for pipeline in self._rich_pipelines:
            result = self._rich_display_result(pipeline)
            if result is None:
                continue
            if pipeline.mode == "boxes":
                shown = pipeline.visible(result)
                is_v2 = isinstance(pipeline, DecisionPipeline)
                cmap = pipeline.class_colors if is_v2 else None
                entries.append({"mode": "boxes", "color": pipeline.color,
                                "boxes": shown, "class_colors": cmap})
                if is_v2:
                    rings = pipeline.selected(result)
                    if rings:
                        entries.append({"mode": "rings", "color": pipeline.color,
                                        "rings": rings, "class_colors": cmap})
                    # patch overlays are a display toggle over the grids kept
                    # from the last compute - no second inference
                    for cls, on in pipeline.show_patches.items():
                        grid = pipeline.last_grids.get(cls)
                        if on and grid is not None:
                            score, gh, gw = grid
                            entries.append({
                                "mode": "patch-scores", "gh": gh, "gw": gw,
                                # Thresholded by `patch_min_score`, the knob
                                # that decides what counts as evidence - NOT by
                                # `display_min_conf`, which is a filter over
                                # decision scores. Drawing the patches at a
                                # different cutoff from the one the rule uses
                                # showed a picture that did not match the
                                # decision it was meant to explain.
                                "score": score,
                                "threshold": pipeline.perceiver.params.patch_min_score,
                                # patches are supporting evidence, never the
                                # decision, so they take the dimmed hue too
                                "color": dim(pipeline.class_colors[cls])})
                label = self._rich_stat_labels.get(pipeline.id)
                if label is not None:
                    label.configure(text=self._rich_stats(pipeline, shown))
            else:
                entries.append({"mode": "patch-scores", "color": pipeline.color,
                                 "score": result.score, "gh": result.gh, "gw": result.gw,
                                 "threshold": pipeline.display_threshold})
                label = self._rich_stat_labels.get(pipeline.id)
                if label is not None:
                    label.configure(text=self._rich_stats(pipeline, result))
        self.canvas.set_rich_detections(entries)

    # -- trim (permanently discards frames outside a selected range) -----------

    def _on_key_trim(self, _event=None) -> None:
        if text_input_focused(self._root):
            return
        if self._trim_start is None:
            self._trim_start = self.idx
            self._trim_end = None
        elif self._trim_end is None:
            self._trim_end = self.idx
        else:
            # both already marked and awaiting confirm - 'c' again starts a
            # fresh selection at the current frame rather than doing nothing
            self._trim_start = self.idx
            self._trim_end = None
        self._update_trim_ui()

    def _update_trim_ui(self) -> None:
        if self._review_only:
            self._trim_status.configure(text="trim disabled in review mode", fg=_FG_DIM)
            self._trim_btns.pack_forget()
            return
        if self._trim_start is None:
            self._trim_status.configure(text="press 'c' to mark the trim start frame",
                                         fg=_FG_DIM)
            self._trim_btns.pack_forget()
        elif self._trim_end is None:
            lo, hi = sorted((self._trim_start, self.idx))
            self._trim_status.configure(
                text=f"trim start={self._trim_start + 1}, now at {self.idx + 1} "
                     f"({hi - lo + 1} frames if marked here) - press 'c' to mark the end",
                fg=_ACCENT)
            self._trim_btns.pack_forget()
        else:
            lo, hi = sorted((self._trim_start, self._trim_end))
            self._trim_status.configure(
                text=f"trim: keep frames {lo + 1}-{hi + 1} of {self.n} "
                     f"({hi - lo + 1} frames) - discards the rest, permanently",
                fg=_FAIL)
            # this runs on every _render() (including every frame during
            # playback), unlike detector_config.py's _show_fields() - only
            # force a repaint on the actual hidden->shown transition, not
            # every time it's already showing, or playback would pay a
            # full update() per frame
            was_mapped = self._trim_btns.winfo_ismapped()
            self._trim_btns.pack(fill="x", pady=(4, 0))
            if not was_mapped:
                repaint_now(self._trim_btns)

    # -- course route: marking where the player passes through each ring ------
    # (2026-09-08, `atlas`.) `Telemetry.ring_index` is a literal 0 on every
    # frame ever recorded and no addon API exposes checkpoint progress, so
    # course progress, completion %, progress-at-takeover and per-ring
    # difficulty are unmeasurable without a hand-marked ring list. One
    # keypress on the frame where the player flies through a ring records
    # that frame's world position; frame order gives ring order.

    def _resolve_course(self) -> CourseId:
        """Which course this episode is on: the course plan alone, plus an
        eval flight read off its name (`courses.resolve_from_plan`, the same
        resolver the picker uses). No trajectory clustering (2026-09-10)."""
        name = Path(self.episode_dir).name
        try:
            plan = plan_courses(self.plan_path)
        except Exception:                       # a broken plan must not stop the viewer
            plan = {}
        return resolve_from_plan([name], plan)[name]

    def _load_route_marks(self) -> list[dict]:
        # Only a PLAN-sourced course can key a route file (course_routes,
        # 2026-09-10). An inferred one would raise inside `marks`, and this
        # runs on OPEN - so an unplanned episode must read as "no marks", not
        # crash the viewer.
        if self._course_id.source != PLAN:
            return []
        return course_routes.marks(self._course_id, self._mode,
                                   str(self.episode_dir), root=self.routes_root)

    def _route_marked_idxs(self) -> list[int]:
        return [int(r["frame_idx"]) for r in self._route_marks]

    def _refuse_without_frame(self, what: str) -> bool:
        """True (and says so) when the current tick has no stored frame.

        Every label is keyed by TICK and judged from PIXELS. On a pruned
        episode most ticks have neither, and the screen shows a placeholder
        rather than a neighbour's frame - so a label created here would
        describe an image the operator never saw. Creating one is refused;
        DELETING a label is not, because removing something wrong must stay
        possible on any tick."""
        if has_frame(self.frames, self.idx):
            return False
        self.label_status.configure(
            text=f"tick {self.idx}: no frame stored - cannot {what} here",
            fg=_FAIL)
        return True

    def _on_key_mark_ring(self, _event=None) -> None:
        """'r' - this frame is where the player passed through a ring."""
        if self.prompt.active or text_input_focused(self._root):
            return
        # The mark is telemetry-derived, but the operator decides "the ring
        # passed HERE" from the picture; on a placeholder that judgement has
        # nothing behind it.
        if self._refuse_without_frame("mark a ring"):
            return
        telem = self.ticks[self.idx].telem
        if telem is None or telem.x is None or telem.y is None:
            self._route_status.configure(
                text=f"frame {self.idx + 1}: telemetry did not decode - no world "
                     f"position to record", fg=_FAIL)
            return
        try:
            self._route_marks = course_routes.mark(
                self._course_id, self._mode, str(self.episode_dir),
                x=float(telem.x), y=float(telem.y),
                game_time=float(telem.game_time),
                frame_idx=self.idx, root=self.routes_root)
        except (ValueError, OSError) as exc:
            self._route_status.configure(text=f"not marked: {exc}", fg=_FAIL)
            return
        self._rebuild_route_rows()

    def _on_key_unmark_ring(self, _event=None) -> None:
        """'R' - drop the mark nearest the playhead.

        Nearest by `game_time`, the join anchor, not by frame index: the
        marks are stored against `game_time` and nothing here may reintroduce
        a positional join (docs/RECORDER_FREEZE.md section 1)."""
        if self.prompt.active or text_input_focused(self._root):
            return
        if not self._route_marks:
            self._route_status.configure(text="nothing marked in this episode", fg=_FG_DIM)
            return
        telem = self.ticks[self.idx].telem
        if telem is None:
            self._route_status.configure(
                text=f"frame {self.idx + 1}: telemetry did not decode - cannot say "
                     f"which mark is nearest", fg=_FAIL)
            return
        try:
            self._route_marks = course_routes.unmark_nearest(
                self._course_id, self._mode, str(self.episode_dir),
                float(telem.game_time), root=self.routes_root)
        except (ValueError, OSError) as exc:
            self._route_status.configure(text=f"not removed: {exc}", fg=_FAIL)
            return
        self._rebuild_route_rows()

    def _remove_route_mark(self, i: int) -> None:
        try:
            self._route_marks = course_routes.unmark_index(
                self._course_id, self._mode, str(self.episode_dir), i,
                root=self.routes_root)
        except (ValueError, OSError) as exc:
            self._route_status.configure(text=f"not removed: {exc}", fg=_FAIL)
            return
        self._rebuild_route_rows()

    def _rebuild_route_rows(self) -> None:
        """The mark list, one row per ring, rebuilt from scratch.

        Only ever called after a write (or at construction) - never from
        `_render`, which runs on every frame during playback. Each row shows
        the world distance to the previous mark, which is what makes a
        duplicate visible: a ~5 yd gap in a column of ~300 yd gaps is one
        ring marked twice. Nothing here enforces uniqueness - nothing in the
        data knows what a ring is, and the threshold that would decide it has
        not been measured (`course_routes`)."""
        for child in list(self._route_list.winfo_children()):
            child.destroy()
        self._route_rows = []

        if self._review_only:
            self._route_header.configure(text="route marking disabled in review mode",
                                          fg=_FG_DIM)
        elif self._course_id.source == NO_SOURCE:
            self._route_header.configure(
                text="this episode's course could not be identified - a route file is "
                     "keyed by course name, so nothing can be marked here. Register it "
                     "with 'Edit plan' first.", fg=_FAIL)
        elif self._course_id.source != PLAN:
            self._route_header.configure(
                text=f"course {self._course_id.display} is inferred from its trajectory, "
                     f"not read from the plan - a route is keyed by the real course "
                     f"name, so nothing can be marked here. Register it with 'Edit "
                     f"plan' first.", fg=_FAIL)
        else:
            self._route_header.configure(
                text=f"course {self._course_id.display} ({self._mode})  |  "
                     f"{len(self._route_marks)} ring"
                     f"{'' if len(self._route_marks) == 1 else 's'} marked in this episode\n"
                     f"'r' = mark a ring pass on this frame, 'R' = remove the nearest mark",
                fg=_FG_DIM)

        gaps = course_routes.spacings(self._route_marks)
        for mark, gap in zip(self._route_marks, gaps):
            row = tk.Frame(self._route_list, bg=_BG)
            row.pack(fill="x")
            gap_text = "  -" if gap is None else f"{gap:7.1f} yd"
            tk.Label(row, text=f"{int(mark['i']) + 1:3d}  f{int(mark['frame_idx']) + 1:<6d}"
                               f"{gap_text}",
                     font=("monospace", 9), fg=_FG, bg=_BG, anchor="w").pack(side="left")
            tk.Button(row, text="x", command=lambda i=int(mark["i"]): self._remove_route_mark(i),
                      font=("monospace", 8), bg="#402020", fg=_FG,
                      activebackground="#5a2a2a").pack(side="right")
            tk.Button(row, text="go", command=lambda f=int(mark["frame_idx"]): self._render(f),
                      font=("monospace", 8), bg="#2a2a34", fg=_FG,
                      activebackground="#3a3a48").pack(side="right", padx=(0, 4))
            self._route_rows.append(row)

        self.timeline_bar.set_ring_marks(self._route_marked_idxs())
        self._update_route_status()

    def _update_route_status(self) -> None:
        """One `configure()` - cheap enough for every frame of playback,
        unlike `_rebuild_route_rows`."""
        marked = {m["frame_idx"]: m for m in self._route_marks}
        here = marked.get(self.idx)
        if here is not None:
            self._route_status.configure(
                text=f"this frame is ring {int(here['i']) + 1} of {len(self._route_marks)}",
                fg=_ACCENT)
        else:
            self._route_status.configure(text="", fg=_FG_DIM)

    # -- course-plan editing (2026-08-24) ----------------------------------
    # `data/course_plan.json` is the registry that says what an episode IS -
    # kind, whether it has been compacted, which policy flew it. Editing it
    # from the timeline means correcting it while looking at the episode,
    # rather than hand-editing JSON from memory afterwards.

    def _refresh_plan_badge(self) -> None:
        e = entry_for(self.episode_dir.name)
        self._plan_badge.configure(text=f"[{e.label()}]" if e and e.label() else "[unregistered]",
                                   fg=_WARN if (e and e.compacted) else _FG_DIM)

    def _on_edit_plan(self) -> None:
        name = self.episode_dir.name
        plan = load_plan()
        cur = entry_for(name) or PlanEntry(
            course=self.manifest.get("course") or "unknown",
            mount=self.manifest.get("mount") or "unknown",
            run_hint=name,
            mode=self._mode,
            n_frames=self.n,
            compacted="compacted_from" in self.manifest)

        win = tk.Toplevel(self.frame)
        win.title(f"Course plan - {name}")
        win.configure(bg=_BG)
        win.transient(self.frame.winfo_toplevel())
        tk.Label(win, text=name, font=("monospace", 11, "bold"), fg=_FG, bg=_BG,
                 anchor="w").grid(row=0, column=0, columnspan=2, sticky="w",
                                  padx=10, pady=(10, 6))

        # every field offers what is already in use plus free text, so a value
        # is picked rather than respelled - the plan already contains both
        # "bronze_courier" and "Bronze_courier" from before this existed
        choices = {f: distinct_values(plan, f) for f in EDITABLE_FIELDS}
        choices["kind"] = sorted(set(choices["kind"]) | set(KINDS))
        # canonical sections first, then anything already in use - so the
        # right answer is the easy one but a hand-set value is not destroyed
        choices["section"] = list(SECTIONS_KNOWN) + [c for c in choices["section"]
                                                     if c not in SECTIONS_KNOWN]
        # `mode` is offered the same way, and seeded from the episode's own
        # manifest when the plan has never heard of this run - the manifest is
        # where a finished recording says which mode it was.
        choices["mode"] = list(MODES) + [c for c in choices["mode"]
                                         if c not in MODES]
        choices["compacted"] = ["True", "False"]
        vars_ = {}
        for i, f in enumerate(EDITABLE_FIELDS, start=1):
            tk.Label(win, text=f, font=("monospace", 10), fg=_FG_DIM, bg=_BG,
                     anchor="w").grid(row=i, column=0, sticky="w", padx=(10, 8), pady=3)
            v = tk.StringVar(value=str(getattr(cur, f)))
            vars_[f] = v
            # Type-to-search: the same pick-a-name fields the recorder and the
            # live-control plan row have, and the same pools behind them.
            bind_name_typeahead(
                ttk.Combobox(win, textvariable=v, values=choices[f],
                             width=max(28, *(len(c) for c in choices[f] or [""]))),
                choices[f],
            ).grid(row=i, column=1, sticky="ew", padx=(0, 10), pady=3)

        status = tk.Label(win, text="", font=("monospace", 9), fg=_FAIL, bg=_BG)
        status.grid(row=len(EDITABLE_FIELDS) + 1, column=1, sticky="w", padx=(0, 10))

        def save() -> None:
            vals = {f: vars_[f].get().strip() for f in EDITABLE_FIELDS}
            if vals["kind"] not in KINDS:
                status.configure(text=f"kind must be one of {', '.join(KINDS)}")
                return
            if vals["section"] not in choices["section"]:
                status.configure(text=f"section: pick one of {', '.join(SECTIONS_KNOWN)}")
                return
            if vals["mode"] not in choices["mode"]:
                status.configure(text=f"mode: pick one of {', '.join(MODES)}")
                return
            entry = PlanEntry(
                course=vals["course"] or "unknown", mount=vals["mount"] or "unknown",
                run_hint=name, section=vals["section"] or "manual",
            mode=vals["mode"] or self._mode, kind=vals["kind"],
                compacted=vals["compacted"].strip().lower() in ("true", "1", "yes"),
                policy=vals["policy"], n_frames=self.n,
                note=vals["note"])
            try:
                upsert_entry(entry)
            except OSError as exc:
                status.configure(text=f"could not write: {exc}")
                return
            self._refresh_plan_badge()
            win.destroy()

        btns = tk.Frame(win, bg=_BG)
        btns.grid(row=len(EDITABLE_FIELDS) + 2, column=1, sticky="e", padx=(0, 10),
                  pady=(6, 10))
        tk.Button(btns, text="Save", command=save, bg="#204020", fg=_FG,
                  activebackground="#2a5a2a").pack(side="left")
        tk.Button(btns, text="Cancel", command=win.destroy, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(6, 0))
        win.columnconfigure(1, weight=1)
        win.update_idletasks()
        win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
        win.grab_set()

    def _cancel_trim(self) -> None:
        self._trim_start = None
        self._trim_end = None
        self._update_trim_ui()

    def _confirm_trim(self) -> None:
        lo, hi = sorted((self._trim_start, self._trim_end))
        self._trim_confirm_btn.configure(state="disabled")
        self._trim_cancel_btn.configure(state="disabled")
        self._trim_status.configure(text="trimming ...", fg=_FG_DIM)
        episode_dir, labels_path = self.episode_dir, self.labels_path

        def worker() -> None:
            try:
                trim_episode(episode_dir, lo, hi, labels_path=labels_path)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("trim_error", str(exc)))
                return
            self._q.put(("trim_done", None))

        threading.Thread(target=worker, daemon=True).start()

    def _reload_episode(self) -> None:
        """Re-reads the episode from disk after a trim - `self.frames` was
        a memmap onto the pre-trim `frames.bin`; that file's now been
        replaced (the old memmap keeps working against the old, now-
        unlinked-by-name inode until GC'd, it just doesn't see the trimmed
        data), so every piece of per-frame-index state needs rebuilding,
        not just the raw arrays."""
        self.manifest, self.frames, self.ticks = read_episode(self.episode_dir)
        self.n = len(self.ticks)
        self.idx = min(self.idx, self.n - 1)
        self._load_gt()
        self._perception_cache.clear()
        self._cmp_cache.clear()
        self._cmp_shown.clear()
        self._rich_cache.clear()
        self._rich_latest.clear()
        self._avg_fps = self._compute_avg_fps()
        self._base_delay_ms = 1000.0 / self._avg_fps
        self.timeline_bar.set_episode(self.n)
        self._refresh_timeline_bar_data()
        self._route_marks = self._load_route_marks()
        self._rebuild_route_rows()
        self._render(self.idx)

    def _poll(self) -> None:
        self._drain_queue()
        self._poll_job = self._root.after(_POLL_MS, self._poll)

    def _drain_queue(self) -> None:
        """Hand every finished background job to the UI.

        Split out of `_poll` (2026-08-27) so `_play_tick` can call it on
        the playback tick instead of waiting for the next `_POLL_MS` one.
        On the 100 ms timer alone, a detection finishing at t+20 ms sat in
        the queue until t+100 and the *next* detection was not launched
        until then either - so the overlay refreshed at 10 Hz against a
        30 Hz image no matter how fast the detector was, which is most of
        why predictions visibly trailed the frame during autoplay.
        """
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
                    self._chase_detection()
                elif kind == "detect_error":
                    self._detect_in_flight = False
                    self._chase_detection()
                elif kind == "comparison_ready":
                    cmp_id, pipeline = item[1], item[2]
                    self._comparisons.append(pipeline)
                    self._add_comparison_row(pipeline)
                    self._cmp_status.configure(text=f"added {pipeline.name}", fg=_ACCENT)
                    self._request_comparison(pipeline, self.idx)
                elif kind == "comparison_build_error":
                    _cmp_id, name, msg = item[1], item[2], item[3]
                    self._cmp_status.configure(text=f"{name}: {msg}", fg=_FAIL)
                elif kind == "comparison_done":
                    key, cmp_id, result = item[1], item[2], item[3]
                    self._cmp_in_flight.discard(cmp_id)
                    self._cmp_cache[key] = result
                    self._apply_comparison(cmp_id, result)
                    wanted = self._cmp_wanted.get(cmp_id)
                    if wanted is not None and (cmp_id, wanted) not in self._cmp_cache:
                        pipeline = self._pipeline_by_id(cmp_id)
                        if pipeline is not None:
                            self._launch_comparison(pipeline, wanted)
                elif kind == "comparison_error":
                    key, cmp_id, msg = item[1], item[2], item[3]
                    self._cmp_in_flight.discard(cmp_id)
                    self._cmp_cache[key] = None
                    self._apply_comparison(cmp_id, None)
                    pipeline = self._pipeline_by_id(cmp_id)
                    pname = pipeline.name if pipeline is not None else str(cmp_id)
                    self._cmp_status.configure(text=f"{pname}: {msg}", fg=_FAIL)
                    wanted = self._cmp_wanted.get(cmp_id)
                    if wanted is not None and (cmp_id, wanted) not in self._cmp_cache:
                        if pipeline is not None:
                            self._launch_comparison(pipeline, wanted)
                elif kind == "trim_done":
                    self._trim_start = None
                    self._trim_end = None
                    self._trim_confirm_btn.configure(state="normal")
                    self._trim_cancel_btn.configure(state="normal")
                    self._reload_episode()  # ends in _render(), which calls _update_trim_ui()
                elif kind == "trim_error":
                    self._trim_confirm_btn.configure(state="normal")
                    self._trim_cancel_btn.configure(state="normal")
                    self._trim_status.configure(text=f"trim failed: {item[1]}", fg=_FAIL)
                elif kind == "rich_ready":
                    rich_id, pipeline = item[1], item[2]
                    self._rich_pipelines.append(pipeline)
                    self._add_rich_row(pipeline)
                    self._rich_status.configure(text=f"added {pipeline.name}", fg=_ACCENT)
                    self._request_rich(pipeline, self.idx)
                    self._redraw_rich_detections()
                elif kind == "rich_build_error":
                    _rich_id, name, msg = item[1], item[2], item[3]
                    self._rich_status.configure(text=f"{name}: {msg}", fg=_FAIL)
                elif kind == "rich_done":
                    key, rich_id, result = item[1], item[2], item[3]
                    self._rich_in_flight.discard(rich_id)
                    self._rich_cache[key] = result
                    self._apply_rich(rich_id, result)
                    wanted = self._rich_wanted.get(rich_id)
                    if wanted is not None and (rich_id, wanted) not in self._rich_cache:
                        pipeline = self._rich_pipeline_by_id(rich_id)
                        if pipeline is not None:
                            self._launch_rich(pipeline, wanted)
                elif kind == "rich_error":
                    key, rich_id, msg = item[1], item[2], item[3]
                    self._rich_in_flight.discard(rich_id)
                    self._rich_cache[key] = None
                    self._apply_rich(rich_id, None)
                    pipeline = self._rich_pipeline_by_id(rich_id)
                    pname = pipeline.name if pipeline is not None else str(rich_id)
                    self._rich_status.configure(text=f"{pname}: {msg}", fg=_FAIL)
                    wanted = self._rich_wanted.get(rich_id)
                    if wanted is not None and (rich_id, wanted) not in self._rich_cache:
                        if pipeline is not None:
                            self._launch_rich(pipeline, wanted)
        except queue.Empty:
            pass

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

    def _on_timeline_seek(self, idx: int) -> None:
        """`self.timeline_bar`'s click/drag callback - always a raw frame
        index (the bar shows the full episode, color strip and all, even in
        review mode). Review mode snaps to whichever labeled frame is
        actually nearest, since those are the only legal positions there."""
        nav = self._nav()
        if nav is not None:
            idx = min(nav[0], key=lambda li: abs(li - idx))
        elif self._review_only:
            return
        if idx != self.idx:
            self._render(idx, update_bar=False)

    def _nav(self) -> tuple[list[int], dict[int, int]] | None:
        """The ticks navigation moves over, or `None` for every tick.

        Review mode walks labeled frames; a PRUNED episode walks the ticks
        that have a frame, because at ~28% density raw stepping spends most
        presses on placeholders. `[` / `]` still step raw ticks, so a
        placeholder stays reachable deliberately."""
        if self._review_only:
            return (self._labeled_idxs, self._labeled_pos) if self._labeled_idxs else None
        if self.sparse and self._stored:
            return self._stored, self._stored_pos
        return None

    def step(self, delta: int) -> None:
        nav = self._nav()
        if nav is None:
            if self._review_only:
                return              # review mode with nothing labeled
            self._render(max(0, min(self.n - 1, self.idx + delta)))
            return
        idxs, pos_of = nav
        pos = pos_of.get(self.idx)
        if pos is None:             # between islands: land on the nearest
            pos = min(range(len(idxs)), key=lambda i: abs(idxs[i] - self.idx))
            delta = 0 if idxs[pos] != self.idx else delta
        self._render(idxs[max(0, min(len(idxs) - 1, pos + delta))])

    def step_raw(self, delta: int) -> None:
        """One tick, stored or not - the deliberate way onto a placeholder."""
        self._render(max(0, min(self.n - 1, self.idx + delta)))

    def toggle_play(self) -> None:
        self.playing = not self.playing
        self.play_btn.configure(text="Pause [space]" if self.playing else "Play [space]")
        if self.playing:
            self._play_tick()
        else:
            # the lead is zero while paused, so this asks for the frame the
            # user actually stopped on - without it, pausing on a frame the
            # prefetch never covered would leave the fallback overlay (a
            # neighbouring frame's detection) sitting there for good, since
            # nothing re-renders again until the next navigation.
            self._request_detection(self.idx)
            self._request_rich_all(self.idx)

    def _play_tick(self) -> None:
        if not self.playing:
            return
        # before advancing, not after: results that finished during the
        # last frame interval get cached and redrawn against the frame
        # about to be shown, and the next prefetch is launched now rather
        # than up to _POLL_MS later
        self._drain_queue()
        if not self.playing:
            return          # a drained message (e.g. a reload) stopped playback
        nav = self._nav()
        if nav is not None:
            idxs, pos_of = nav
            pos = pos_of.get(self.idx, -1)
            if pos < 0 or pos >= len(idxs) - 1:
                self.playing = False
                self.play_btn.configure(text="Play [space]")
                return
            next_idx = idxs[pos + 1]
        else:
            if self.idx >= self.n - 1:
                self.playing = False
                self.play_btn.configure(text="Play [space]")
                return
            next_idx = self.idx + 1
        t0 = perf_counter()
        self._render(next_idx, fast=True)
        render_cost_ms = (perf_counter() - t0) * 1000
        mult = max(0.05, self.speed_mult.get())
        delay_ms = max(1, round(self._base_delay_ms / mult - render_cost_ms))
        self._play_job = self._root.after(delay_ms, self._play_tick)

    def _placeholder(self) -> np.ndarray:
        """A blank frame at the episode's own shape, for a tick whose pixels
        were pruned away.

        Deliberately NOT the nearest stored frame. `SparseFrames` raises
        rather than serving a neighbour (RECORDER_FREEZE section 2) precisely
        so a wrong frame cannot reach a label, and showing one here would put
        that back - the operator would be judging pixels from another tick.
        A real array (not None) keeps the canvas' fit-scale and click
        geometry defined."""
        if self._placeholder_img is None:
            h, w, c = self.manifest.get("frame_shape", (1072, 1920, 3))
            img = np.zeros((int(h), int(w), int(c)), dtype=np.uint8)
            img[:] = 24
            self._placeholder_img = img
        return self._placeholder_img

    def _image_for(self, idx: int) -> np.ndarray:
        return self.frames[idx] if has_frame(self.frames, idx) else self._placeholder()

    def _render(self, idx: int, update_bar: bool = True, fast: bool = False) -> None:
        self.idx = idx
        if update_bar:
            self.timeline_bar.set_position(idx)

        self.canvas.show_image(self._image_for(idx), fast=fast or self.playing)
        self._refresh_gt_overlay()
        self._request_detection(idx)
        self._request_comparisons(idx)
        self._request_rich_all(idx)
        self._redraw_comparison_arrows()  # "recorded" arrow always updates instantly
        self._update_trim_ui()  # live-updates the tentative end-of-range preview while scrubbing
        self._update_route_status()  # one configure(); the row list is rebuilt only on a write

        tick = self.ticks[idx]
        pos_text = f"{idx + 1}/{self.n}  seq={tick.seq}"
        if self._review_only:
            pos_text = ("no labeled frames in this episode" if not self._labeled_idxs else
                        f"labeled {self._labeled_pos.get(idx, 0) + 1}/{len(self._labeled_idxs)}"
                        f"  (frame {idx + 1}/{self.n})  seq={tick.seq}")
        self.pos_label.configure(text=pos_text)
        self._render_telem(tick)
        self._render_action(tick)

    # -- side panels (ported from scripts/view_episode.py, unchanged) -----------

    def _render_telem(self, tick) -> None:
        self.telem_label.configure(text=format_telem_text(tick.telem),
                                    fg=_FAIL if tick.telem is None else _FG)

    def _render_action(self, tick) -> None:
        a = tick.action
        self.action_label.configure(text=format_action_text(a))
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

    def _on_click(self, event, cls: str = CURRENT) -> None:
        if self.prompt.active:
            return
        if self._refuse_without_frame("draw a box"):
            return
        # drag past the frame edge to box a partly-off-screen ring; the
        # corner is clamped in normalized space below (boxes_geom)
        px_py = self.canvas.image_coords(event, allow_outside=True)
        if px_py is None:
            return
        px, py = px_py

        # started with one button, continued with the other: ambiguous class,
        # so the new button wins and the box restarts
        if self.canvas.has_pending_corner and self.canvas.pending_tag != cls:
            self.canvas.clear_pending()

        if not self.canvas.has_pending_corner:
            self.canvas.start_pending_corner(event, px, py, tag=cls,
                                              color=CLASS_COLORS[cls])
            return

        x0p, y0p = self.canvas.pop_pending_corner()
        h, w = self.frames[self.idx].shape[:2]
        x0, x1 = sorted((x0p, px))
        y0, y1 = sorted((y0p, py))
        u0, v0 = to_uv(x0, y0, w, h)
        u1, v1 = to_uv(x1, y1, w, h)
        bbox = clamp_box([u0, v0, u1, v1])
        if is_degenerate(bbox):
            return              # drawn entirely outside the frame
        self._pending_box = {"bbox": bbox, "cls": cls}
        self._refresh_gt_overlay()

        def changed(occlusion, traversable) -> None:
            if self._pending_box is not None:
                self._pending_box["occlusion"] = occlusion
                self._pending_box["traversable"] = traversable
                self._refresh_gt_overlay()

        def done(occlusion, traversable) -> None:
            self._pending_box = None
            self._add_box(bbox, cls, occlusion, traversable)

        def cancelled() -> None:
            self._pending_box = None
            self._refresh_gt_overlay()

        self.prompt.ask(cls, done, cancelled, on_change=changed)

    def _on_key_none(self, _event=None) -> None:
        """Explicit "no ring visible" negative - an empty box list, which
        is training signal, unlike an unlabelled frame."""
        if self.prompt.active or text_input_focused(self._root):
            return
        if self._refuse_without_frame('label "no ring"'):
            return
        self.canvas.clear_pending()
        tick = self.ticks[self.idx]
        set_label(self.labels_path, str(self.episode_dir), self.idx, tick.seq, [])
        self.gt_boxes[self.idx] = []
        self._refresh_gt_overlay()
        self.label_status.configure(text=f"frame_idx={self.idx}: no ring visible", fg=_ACCENT)

    def _on_key_clear(self, _event=None) -> None:
        """Peels back one step: pending corner, then the last box on this
        frame, then the frame's record entirely."""
        if self.prompt.active or text_input_focused(self._root):
            return
        if self.canvas.has_pending_corner:
            self.canvas.clear_pending()
            return
        tick = self.ticks[self.idx]
        if self.gt_boxes.get(self.idx):
            labels = pop_last_box(self.labels_path, str(self.episode_dir), self.idx, tick.seq)
            self.gt_boxes[self.idx] = boxes_of(labels, str(self.episode_dir), self.idx)
            self._refresh_gt_overlay()
            self.label_status.configure(text=f"removed last box on frame_idx={self.idx}",
                                        fg=_FG_DIM)
            return
        remove_label(self.labels_path, str(self.episode_dir), self.idx)
        self.gt_boxes.pop(self.idx, None)
        self._refresh_gt_overlay()
        self.label_status.configure(text=f"cleared label for frame_idx={self.idx}", fg=_FG_DIM)

    def _add_box(self, bbox: list[float], cls: str, occlusion: str,
                 traversable: str | None) -> None:
        """Adds one classified box. `current` replaces an existing current;
        `next` boxes accumulate (see labels_io.add_box)."""
        if self._refuse_without_frame("add a box"):
            return
        self.canvas.clear_pending()
        tick = self.ticks[self.idx]
        labels = add_box(self.labels_path, str(self.episode_dir), self.idx, tick.seq,
                         bbox, cls, occlusion=occlusion, traversable=traversable)
        self.gt_boxes[self.idx] = boxes_of(labels, str(self.episode_dir), self.idx)
        self._refresh_gt_overlay()
        detail = f"{occlusion}" + (f"/{traversable}" if traversable else "")
        self.label_status.configure(
            text=f"frame_idx={self.idx}: saved {cls} ({detail}), "
                 f"{len(self.gt_boxes[self.idx])} box(es)",
            fg=CLASS_COLORS[cls])
