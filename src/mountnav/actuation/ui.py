"""Persistent-connection live-control UI (2026-08-21) - lets the user
switch between all the trained detectors in `data/models/` and try each
live without retyping `scripts/live_control.py`'s whole CLI invocation
every time, same actual pain point `mountnav.recorder.ui.RecorderApp`
solved for recording (2026-08-16) and the same fix: connect the expensive
stuff once (`Grabber`'s portal picker, `LiveInputMonitor`'s evdev device
enumeration), then Start/Stop as many live-control sessions as you like
against it.

Reuses, not reimplements: `mountnav.viewer.detector_config.
DetectorConfigPanel`/`build_detector` for model selection - the exact
same widget `label_view.py`'s timeline screen uses, so picking a model
here is the identical choice; `mountnav.actuation.live_session.
run_live_control` for the loop itself, extracted from `scripts/
live_control.py` for exactly this reuse. Two panels are embedded - the
second, optional one (leave its kind "none" to disable) wraps the first
in a `mountnav.perception.fallback.FallbackDetector` (2026-08-21 user
request: try one detector, fall back to a second only when the first
finds nothing - e.g. YOLO's precision with the trained head's better
recall on hard frames).

Threading: `build_detector()` (loads a real model, can take a moment) and
the live-control session itself both run on a background thread, same
`queue.Queue` + `root.after()` poll pattern as `RecorderApp` - Tk keeps
rendering/responding throughout.

2026-08-22: a second steering mode, "policy" - the chunked BC policy
(`mountnav.policy`) drives the mouse directly from pixels via
`run_policy_control`, no detector/tracker/pursuit involved (the detector
panels are ignored in that mode). Sessions in policy mode record a
`policy.jsonl` chunk sidecar alongside the episode for offline
prediction-vs-actual-movement gap analysis.

2026-08-26: policy mode no longer assumes a v1 feature stack.
`build_feature_runtime` dispatches on the checkpoint's own meta, so a
perception_v2 policy loads its detectors from the `detections` variant it
was trained on (weights included) and a v1 baseline is unaffected. Nothing
in this file selects a generation - the checkpoint does.

2026-08-26: a third session type, "Speed test" - the rule-based speed
controller (`mountnav.actuation.speed_control`) live, with no detector, no
policy and no steering at all (`mountnav.actuation.speed_session`). It is a
button rather than a steering mode because it does not steer: the human
flies and the rule only presses ability keys, so a live misfire can only be
the rule or the key injection.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import ttk

from evdev import ecodes

from mountnav.actuation.live_input import LiveInputMonitor
from mountnav.actuation.live_session import run_live_control
from mountnav.actuation.logging import LoggingActuator
from mountnav.actuation.flight_config import (
    changed_lines, form_banner, snapshot, summary_lines, verify_manifest, warnings,
)
from mountnav.actuation.prefs import load_prefs, restorable, save_prefs
from mountnav.recorder.plan import (
    DEFAULT_MODE, DEFAULT_PLAN_PATH, MODES, SECTIONS_ATLAS,
    distinct_values, load_plan, next_run_hint, normalize_name, recorded_runs,
    plannable,
)
from mountnav.actuation.speed_control import (
    SpeedControlConfig, SpeedController)
from mountnav.actuation.speed_session import run_speed_test
from mountnav.actuation.tk_fields import bind_name_typeahead, bind_text_editing
from mountnav.disk_guard import check_free
from mountnav.actuation.uinput_actuator import COUNTS_PER_DEGREE, UInputActuator
from mountnav.capture.factory import make_grabber
from mountnav.perception.dino_head import default_device
from mountnav.perception.fallback import FallbackDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.policy.live import (
    DEFAULT_PLAN_TICK_S, build_feature_runtime, run_policy_control,
)
from mountnav.policy.live_v2 import perception_generation
from mountnav.policy.live_chunked import run_chunked_policy_control
from mountnav.policy.model import load_policy
from mountnav.recorder.session import addon_version, git_sha
from mountnav.tracking.tracker import Tracker
from mountnav.stages import (
    active_stage, default_model, kind_dir, labels_path, load_stages, model_from_ref,
    model_path, model_ref, set_active_stage,
)
from mountnav.viewer.detector_config import DetectorConfigPanel, build_detector
from mountnav.viewer.labels_io import CLASSES
from mountnav.viewer.tk_utils import repaint_now

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_FAIL = "#ff4040"
_TOGGLE_KEY_NAME = "KEY_F3"   # matches live_control.py's own default, not exposed here
_TOGGLE_KEY_CODE = getattr(ecodes, _TOGGLE_KEY_NAME)
_POLL_MS = 100
EPISODES_ROOT = Path("data/episodes")
#: One shared log of flight reviews, for comparing runs side by side.
REVIEW_LOG = Path("docs/flight_reviews.md")


def _record_dir_for(name: str) -> Path:
    """A recording NAME becomes `data/episodes/<name>`; an explicit path is
    passed through so a pasted absolute path still works."""
    p = Path(name)
    return p if (p.is_absolute() or len(p.parts) > 1) else EPISODES_ROOT / name


def _policy_name(text: str) -> str:
    """Whatever was typed, pasted or browsed -> just the checkpoint name.

    The field shows `policy_hybrid_gated`, never a path (2026-08-24): the
    stage and kind directories are constant across every flight, so they were
    pure noise in a field you retype all evening. `stages.model_from_ref`
    resolves a bare name back through the stage layout."""
    text = (text or "").strip()
    if not text:
        return ""
    return Path(text).stem or text


def format_rule_status(r: dict | None) -> tuple[str, str]:
    """The speed rule's live state as `(suffix, colour)` for the policy
    status line. `None` (no controller attached) -> `("", _FG_DIM)`, so a
    flight with the rule off shows exactly the line it always did.

    Split out of `_handle` to be testable without a display, and shaped after
    `speed_session`'s `speed_status` branch rather than inventing a second
    style for the same information.

    The un-armed SLOW marker is the reason this exists. Everything else here
    is context; `SLOW OFF` means the RESCUE rule cannot fire at all, which is
    the state that cost a whole flight (2026-08-27) with nothing on screen to
    show it. It gets the shout marks and it turns the whole line red, because
    a dim grey field among eight others is exactly what was missed before.
    """
    if r is None:
        return "", _FG_DIM
    speed = "  n/a" if r["speed"] is None else f"{r['speed']:5.1f}"
    where = {True: "gnd", False: "air"}.get(r["grounded"], "?")
    if r["slow_armed"]:
        slow = "SLOW:armed"
    else:
        off = "" if r["slow_off_s"] is None else f" {r['slow_off_s']:.1f}"
        rearm = "" if r["slow_rearm_s"] is None else f"/{float(r['slow_rearm_s']):.0f}"
        slow = f"!! SLOW OFF{off}{rearm}s !!" if off else "!! SLOW OFF !!"
    last = (f"{r['last_ability']} {r['since_last_s']:.1f}s ago"
            if r["last_ability"] else "none yet")
    counts = " ".join(f"{k}:{v}" for k, v in sorted(r["counts"].items())) or "-"
    return (f"  | spd={speed} {where}  {slow}  last={last}  [{counts}]  "
            f"{r['reason']}",
            _FG_DIM if r["slow_armed"] else _FAIL)


def _close_quietly(resource) -> str | None:
    """`resource.close()`, returning the failure instead of raising it.

    Teardown runs on paths that have no way to report an error usefully and
    must not stop half-done - a portal grabber that throws on close must
    still leave the input monitor closed and the buttons usable."""
    if resource is None:
        return None
    try:
        resource.close()
    except BaseException as exc:  # noqa: BLE001 - teardown must not raise
        return f"{type(exc).__name__}: {exc}"
    return None


def _entry(parent, textvariable, width: int | None = None) -> tk.Entry:
    """A text field that behaves like a text field.

    Every gesture lives in `mountnav.actuation.tk_fields` now, applied to
    every text-bearing widget in the app rather than to whichever one was
    noticed: paste replacing the selection (Tk's X11 `<<Paste>>` leaves the
    old text in place, still selected), Ctrl+A selecting instead of jumping
    to line start, Ctrl+U clearing."""
    kw = {"bg": "#1a1a22", "fg": _FG, "insertbackground": _FG}
    if width is not None:
        kw["width"] = width
    return bind_text_editing(tk.Entry(parent, textvariable=textvariable, **kw))


class LiveControlApp:
    def __init__(self) -> None:
        self.grabber = None
        self.monitor: LiveInputMonitor | None = None
        self._connect_thread: threading.Thread | None = None
        self._session_thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._last_record_dir: Path | None = None
        self._q: queue.Queue = queue.Queue()
        #: Consecutive polls that have seen a dead session thread with the
        #: handle still set. Two are needed before acting - see
        #: `_reap_dead_session`.
        self._session_dead_polls = 0
        #: Set once the window is going away, so the poll loop stops
        #: re-arming itself on a destroyed root.
        self._closing = False
        self._prefs = restorable(load_prefs(), policy_exists=self._policy_ref_exists)

        self.root = tk.Tk()
        # Hidden until `run()` shows it (2026-08-26). `_autosize` below calls
        # `update_idletasks`, which MAPS the window - so building the app
        # flashed an unsized, half-painted window on screen before the real
        # geometry was applied. That is ugly at launch and unacceptable in a
        # test: the suite runs while the user is recording their screen, and
        # a window that appears for 200ms lands in the recording.
        self.root.withdraw()
        self.root.title("MountNav live control")
        self.root.configure(bg=_BG)
        # No fixed geometry (2026-08-24): fields were being clipped and the
        # log stole whatever was left. The window is sized to its content once
        # the widgets exist (see _autosize), with a minimum so it cannot
        # collapse and a cap so it cannot exceed the screen.
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_widgets()
        self._autosize()
        self._poll()

    # -- layout ---------------------------------------------------------

    def _build_widgets(self) -> None:
        pad = {"padx": 8, "pady": 4}

        conn = tk.Frame(self.root, bg=_BG)
        conn.pack(fill="x", **pad)
        tk.Label(conn, text="backend", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(
            side="left"
        )
        self.backend_var = tk.StringVar(value=self._pref("backend", "portal"))
        ttk.Combobox(conn, textvariable=self.backend_var, values=["portal", "mss"],
                     state="readonly", width=8).pack(side="left", padx=(4, 12))
        self.connect_btn = tk.Button(conn, text="Connect", command=lambda: self._safely(self._on_connect),
                                      bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.connect_btn.pack(side="left")
        self.disconnect_btn = tk.Button(conn, text="Disconnect", command=lambda: self._safely(self._on_disconnect),
                                         bg="#2a2a34", fg=_FG, activebackground="#3a3a48",
                                         state="disabled")
        self.disconnect_btn.pack(side="left", padx=(4, 0))
        self.conn_status = tk.Label(conn, text="not connected", font=("monospace", 10),
                                     fg=_FG_DIM, bg=_BG)
        self.conn_status.pack(side="left", padx=12)

        tk.Label(self.root, text="detector", font=("monospace", 10, "bold"), fg=_FG, bg=_BG,
                 anchor="w").pack(fill="x", padx=8, pady=(8, 0))
        stage_row = tk.Frame(self.root, bg=_BG)
        stage_row.pack(fill="x", padx=8, pady=(4, 0))
        tk.Label(stage_row, text="stage", font=("monospace", 10), fg=_FG_DIM,
                 bg=_BG).pack(side="left")
        self.stage_var = tk.StringVar(value=active_stage())
        self._stages = {st.name: st for st in load_stages()}
        stage_combo = ttk.Combobox(stage_row, textvariable=self.stage_var,
                                    values=list(self._stages), state="readonly", width=10)
        stage_combo.pack(side="left", padx=(4, 8))
        stage_combo.bind("<<ComboboxSelected>>",
                         lambda _e: self._safely(self._on_stage_change))
        self._stage_note = tk.Label(stage_row, text="", font=("monospace", 8), fg=_FG_DIM,
                                     bg=_BG, anchor="w")
        self._stage_note.pack(side="left", fill="x", expand=True)

        self.detector_panel = DetectorConfigPanel(self.root, stage=self.stage_var.get())
        self.detector_panel.frame.pack(fill="x", padx=8, pady=(0, 4))

        tk.Label(self.root, text="fallback detector (optional - tried only when the primary "
                                  "finds nothing; leave 'none')", font=("monospace", 9), fg=_FG_DIM,
                 bg=_BG, anchor="w").pack(fill="x", padx=8, pady=(4, 0))
        self.fallback_panel = DetectorConfigPanel(self.root, stage=self.stage_var.get())
        self.fallback_panel.frame.pack(fill="x", padx=8, pady=(0, 4))

        tk.Label(self.root, text="steering", font=("monospace", 10, "bold"), fg=_FG,
                 bg=_BG, anchor="w").pack(fill="x", padx=8, pady=(8, 0))
        form = tk.Frame(self.root, bg=_BG)
        form.pack(fill="x", **pad)
        form.columnconfigure(1, weight=1)

        # policy is the default steering mode (2026-08-23): pursuit is the
        # geometric fallback kept for comparison, not the thing being built.
        #
        # Every value below falls back to the documented default and is
        # overridden by what was last used (`actuation.prefs`) - except
        # `record_dir_var`, which is deliberately never remembered: it is
        # generated FROM the policy name, so a stale one names an episode
        # after a model it does not contain.
        self.steering_var = tk.StringVar(value=self._pref("steering", "policy"))
        self.policy_weights_var = tk.StringVar(value="")
        self.plan_tick_var = tk.StringVar(
            value=self._pref("plan_tick_s", str(DEFAULT_PLAN_TICK_S)))
        self.k_p_var = tk.StringVar(value=self._pref("k_p", "200.0"))
        self.k_lead_var = tk.StringVar(value=self._pref("k_lead", "3.0"))
        self.pitch_sign_var = tk.StringVar(value=self._pref("pitch_sign", "1.0"))
        self.record_dir_var = tk.StringVar(value="")
        # Plan registration (2026-09-16). A live recording used to land with no
        # plan row: `next_run_hint` never saw it, so a later run could reuse its
        # number, and the label view could only guess its course. These five
        # fields make a policy flight a registered episode like a recorder one.
        # `regime` is free text, for the DAgger correction/failure split.
        self.course_var = tk.StringVar(value=self._pref("course", ""))
        self.mount_var = tk.StringVar(value=self._pref("mount", ""))
        self.mode_var = tk.StringVar(value=self._pref("mode", DEFAULT_MODE))
        self.section_var = tk.StringVar(value=self._pref("section", "dagger"))
        self.regime_var = tk.StringVar(value=self._pref("regime", ""))
        self.dry_run_var = tk.BooleanVar(value=self._pref("dry_run", False))
        #: Run the rule-based speed controller alongside the policy. Off by
        #: default: it presses real ability keys, and a flight meant to
        #: measure the POLICY should not silently have a second actor in it.
        self.speed_rule_var = tk.BooleanVar(value=self._pref("speed_rule", False))
        self.fresh_only_var = tk.BooleanVar(value=self._pref("fresh_only", True))
        # Execution is a NAMED MODE, not a checkbox buried in a pile of five
        # (2026-08-26). Measured on one unchanged checkpoint: single-step
        # 2.80 yaw reversals/s at 32.5 Hz against chunked+ensemble's 1.02 at
        # 45.6 Hz - a larger effect than any model-side change measured that
        # week, sitting in a control nobody looked at. The default is
        # unchanged (single_step) so no existing habit silently shifts; what
        # changed is that you cannot miss which one is selected.
        self.execution_var = tk.StringVar(
            value=self._pref("execution",
                             "chunked" if self._pref("chunked", False) else "single_step"))
        # ACT temporal ensembling, chunked mode only. Off by default so a
        # data-gathering run behaves like every recording made before it.
        self.ensemble_var = tk.BooleanVar(value=self._pref("ensemble", False))
        self.latency_comp_var = tk.BooleanVar(
            value=self._pref("latency_compensate", False))
        # Inference-time knobs exposed 2026-08-24 so a theory round can sweep
        # them without a code edit. `ensemble_decay` sets the effective
        # smoothing window: measured, wrong-direction excursions last ~80ms
        # (p90 175ms) and the ensemble spans ~170ms, which is why ensembling
        # cancels them - so this is the knob that trades excursion-suppression
        # against the timidity we spent a day removing.
        self.ensemble_decay_var = tk.StringVar(
            value=self._pref("ensemble_decay", "0.3"))
        self.ensemble_max_var = tk.StringVar(value=self._pref("ensemble_max", "8"))

        steering_combo = ttk.Combobox(form, textvariable=self.steering_var,
                                       values=["policy", "pursuit"], state="readonly", width=8)
        steering_combo.bind("<<ComboboxSelected>>",
                            lambda _e: self._safely(self._show_steering_fields))
        self._row(form, 0, "steering", steering_combo)

        # -- policy-only rows ------------------------------------------------
        weights_row = tk.Frame(form, bg=_BG)
        weights_entry = _entry(weights_row, self.policy_weights_var)
        weights_entry.pack(side="left", fill="x", expand=True)
        # a pasted full path collapses to the name as soon as you leave the field
        weights_entry.bind("<FocusOut>", lambda _e: self.policy_weights_var.set(
            _policy_name(self.policy_weights_var.get())))
        tk.Button(weights_row, text="...", command=lambda: self._safely(self._browse_policy), bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48", width=2).pack(side="left", padx=(2, 0))
        # -- the executor block ----------------------------------------------
        # Its own titled section, directly under the policy and above
        # everything else, because these four settings changed generations
        # apart without anyone noticing and turned out to dominate the metric
        # the comparison was built on (devlog 2026-08-26 03:00 / 03:20).
        exec_title = tk.Label(
            form, text="executor - dominates yaw smoothness; check before comparing runs",
            font=("monospace", 9, "bold"), fg="#e0a040", bg=_BG, anchor="w")
        exec_title.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 2))
        execution_combo = ttk.Combobox(
            form, textvariable=self.execution_var,
            values=["chunked", "single_step"], state="readonly", width=12)
        execution_combo.bind("<<ComboboxSelected>>",
                             lambda _e: self._safely(self._refresh_banner))
        ensemble_check = tk.Checkbutton(
            form, text="temporal ensemble (average overlapping plans - chunked only)",
            variable=self.ensemble_var, fg=_FG, bg=_BG, selectcolor="#1a1a22",
            activebackground=_BG, activeforeground=_FG, anchor="w")
        self._policy_rows = [
            self._row(form, 1, "policy (name only)", weights_row),
            [exec_title],
            self._row(form, 3, "execution mode", execution_combo),
            self._row(form, 4, "ensemble", ensemble_check),
            self._row(form, 5, "ensemble decay (higher = trust newest plan more)",
                      _entry(form, self.ensemble_decay_var, width=10)),
            self._row(form, 6, "ensemble max plans (overlapping plans averaged)",
                      _entry(form, self.ensemble_max_var, width=10)),
            self._row(form, 7, "plan tick s (seconds one chunk step covers)",
                      _entry(form, self.plan_tick_var, width=10)),
        ]
        # -- pursuit-only rows -----------------------------------------------
        self._pursuit_rows = [
            self._row(form, 8, "k_p (pursuit gain)",
                      _entry(form, self.k_p_var, width=10)),
            self._row(form, 9, "k_lead (pursuit lead)",
                      _entry(form, self.k_lead_var, width=10)),
        ]
        pitch_combo = ttk.Combobox(form, textvariable=self.pitch_sign_var,
                                    values=["1.0", "-1.0"], state="readonly", width=8)
        self._row(form, 10, "pitch sign", pitch_combo)

        # record dir is generated on demand, never traced - an auto-updating
        # path that changes under you while you are editing it is worse than
        # a button that fills it in when asked
        rec_row = tk.Frame(form, bg=_BG)
        _entry(rec_row, self.record_dir_var).pack(side="left", fill="x", expand=True)
        tk.Button(rec_row, text="gen", command=lambda: self._safely(self._suggest_record_dir), bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(side="left", padx=(2, 0))
        tk.Button(rec_row, text="clear", command=lambda: self.record_dir_var.set(""),
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left", padx=(2, 0))
        self._row(form, 11, "record name (blank = don't record)", rec_row)

        plan_row = tk.Frame(form, bg=_BG)
        _plan = load_plan(DEFAULT_PLAN_PATH)
        for var, values, width in (
                (self.course_var, distinct_values(_plan, "course"), 24),
                (self.mount_var, distinct_values(_plan, "mount"), 14),
                (self.mode_var, list(MODES), 10),
                (self.section_var, list(SECTIONS_ATLAS), 13),
                (self.regime_var, ["", "correction", "failure"], 11)):
            # state="normal", like the recorder's: a course flown for the first
            # time is not in the plan yet and still has to be typeable.
            # `bind_name_typeahead` narrows the dropdown as it is typed into;
            # it never narrows what can be entered, so the first-flight case
            # above still works with an empty suggestion list on screen.
            bind_name_typeahead(
                bind_text_editing(ttk.Combobox(plan_row, textvariable=var,
                                               values=values, width=width)),
                values,
            ).pack(side="left", padx=(0, 3))
        self._row(form, 12, "plan: course / mount / mode / section / regime", plan_row)

        self._checks = tk.Frame(form, bg=_BG)
        self._checks.grid(row=13, column=1, sticky="w", pady=(4, 0))
        # grid-managed rows and pack-managed checkboxes are tracked
        # separately: a hidden widget reports no geometry manager, so asking
        # it at hide-time picks the wrong branch
        self._all_checks: list[tuple[tk.Checkbutton, bool]] = []
        for text, var, policy_only in (
                ("dry run (no real mouse injection)", self.dry_run_var, False),
                ("steer only on fresh detection", self.fresh_only_var, False),
                ("latency-compensate (start a chunk at its elapsed step)",
                 self.latency_comp_var, True),
                ("speed rule (agent presses surge/ascent from telemetry)",
                 self.speed_rule_var, True)):
            cb = tk.Checkbutton(self._checks, text=text, variable=var, fg=_FG, bg=_BG,
                                selectcolor="#1a1a22", activebackground=_BG,
                                activeforeground=_FG, anchor="w")
            self._all_checks.append((cb, policy_only))

        # -- always-visible "about to fly" banner ----------------------------
        # The form half of the flight config, on screen at all times rather
        # than only in a log line at Start. It carries the dry-run state,
        # which now PERSISTS across restarts and so can be inherited from
        # last night without a decision - the one remembered setting that can
        # make a whole evening's flights steer nothing.
        self.banner = tk.Label(form, text="", font=("monospace", 10, "bold"),
                               fg=_FG, bg=_BG, anchor="w", justify="left")
        self.banner.grid(row=14, column=0, columnspan=2, sticky="ew", pady=(8, 2))
        for var in (self.steering_var, self.policy_weights_var, self.execution_var,
                    self.speed_rule_var,
                    self.ensemble_var, self.ensemble_decay_var, self.ensemble_max_var,
                    self.plan_tick_var, self.dry_run_var, self.k_p_var,
                    self.k_lead_var):
            var.trace_add("write", lambda *_a: self._refresh_banner())

        self._show_steering_fields()
        self._on_stage_change()
        self._refresh_banner()          # never show an empty banner at launch
        # AFTER the stage pass, which points every model field at that
        # stage's defaults - restoring the remembered policy before it would
        # be overwritten by the default it is meant to replace.
        remembered = self._prefs.get("policy")
        if remembered:
            self.policy_weights_var.set(str(remembered))

        controls = tk.Frame(self.root, bg=_BG)
        controls.pack(fill="x", **pad)
        self.start_btn = tk.Button(controls, text="Start", command=lambda: self._safely(self._on_start),
                                    bg="#204020", fg=_FG, activebackground="#2a5a2a",
                                    state="disabled")
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(controls, text="Stop", command=lambda: self._safely(self._on_stop),
                                   bg="#402020", fg=_FG, activebackground="#5a2a2a",
                                   state="disabled")
        self.stop_btn.pack(side="left", padx=(4, 0))
        # Its own button rather than a third entry in the steering combo
        # (2026-08-26): this is not a steering mode, it is the ABSENCE of
        # one - no detector, no policy, nothing commanded but ability keys -
        # and burying it among the flight modes would suggest it flies.
        self.speed_btn = tk.Button(
            controls, text="Speed test",
            command=lambda: self._safely(self._on_start_speed_test),
            bg="#2a2a34", fg=_FG, activebackground="#3a3a48", state="disabled")
        self.speed_btn.pack(side="left", padx=(12, 0))
        tk.Button(controls, text="Edit review", command=lambda: self._safely(self._on_edit_review),
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(
                      side="left", padx=(12, 0))
        self.session_status = tk.Label(controls, text="idle", font=("monospace", 10),
                                        fg=_FG_DIM, bg=_BG)
        self.session_status.pack(side="left", padx=12)

        self.status_label = tk.Label(self.root, text="", font=("monospace", 9), fg=_FG_DIM,
                                      bg=_BG, anchor="w", justify="left")
        self.status_label.pack(fill="x", padx=8)

        log_frame = tk.Frame(self.root, bg=_BG)
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = tk.Text(log_frame, bg="#1a1a22", fg=_FG, font=("monospace", 9),
                            state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True)

        self._last_suggested_record_dir = ""

    # -- what is about to be flown ------------------------------------------

    def _form_config(self) -> dict:
        """The half of the flight configuration the FORM owns.

        Separated from the checkpoint-derived half because these are the
        settings that drift: nothing about a checkpoint records which
        executor it was flown under, so `ensemble_decay` could differ across
        a whole generation of flights with no trace anywhere until somebody
        diffed manifests by hand (devlog 2026-08-26 03:00)."""
        policy_mode = self.steering_var.get() == "policy"
        values = {
            "steering": self.steering_var.get(),
            "pitch_sign": self.pitch_sign_var.get(),
            "backend": self.backend_var.get(),
            "dry_run": bool(self.dry_run_var.get()),
            "speed_rule": bool(self.speed_rule_var.get()),
        }
        if policy_mode:
            values.update({
                "policy": _policy_name(self.policy_weights_var.get()),
                "execution": self.execution_var.get(),
                "temporal_ensemble": bool(self.ensemble_var.get()),
                "ensemble_decay": self.ensemble_decay_var.get(),
                "ensemble_max_plans": self.ensemble_max_var.get(),
                "latency_compensate": bool(self.latency_comp_var.get()),
                "plan_tick_s": self.plan_tick_var.get(),
            })
        else:
            values.update({
                "k_p": self.k_p_var.get(),
                "k_lead": self.k_lead_var.get(),
                "steer_on_fresh_detection_only": bool(self.fresh_only_var.get()),
            })
        return values

    def _refresh_banner(self) -> None:
        text, warn = form_banner(self._form_config())
        self.banner.configure(text=text, fg=_BG if warn else _FG_DIM,
                              bg=_FAIL if warn else _BG)

    def _announce_flight(self, values: dict) -> None:
        """The greppable block, the diff against the last flight, and any
        warnings - logged together so a transcript alone reconstructs what
        was flown and what changed to make it so."""
        for line in summary_lines(values):
            self._log(line)
        for line in changed_lines(self._prefs.get("last_flight") or {}, values):
            self._log(line, error=True)
        for line in warnings(values):
            self._log(line, error=True)
        snap = snapshot(values)
        self._prefs["last_flight"] = snap
        save_prefs({"last_flight": snap})

    # -- sticky form state ---------------------------------------------------

    @staticmethod
    def _policy_ref_exists(ref: str) -> bool:
        """Whether a remembered policy name still resolves to a file.

        Uses the app's own resolver, so a checkpoint that was renamed or
        archived between sessions is dropped rather than restored into a
        field where it would read as a deliberate choice."""
        try:
            return model_from_ref(ref, active_stage()).is_file()
        except (ValueError, OSError):
            return False

    def _pref(self, key: str, default):
        """Last-used value for `key`, typed like `default`.

        JSON gives back str/bool/float; the form wants exactly the type its
        default has, so a stored `0.021` reaches a `StringVar` as `"0.021"`
        rather than as a float Tk would stringify differently."""
        if key not in self._prefs:
            return default
        value = self._prefs[key]
        return bool(value) if isinstance(default, bool) else str(value)

    def _save_prefs(self) -> None:
        """Remember the form. Called when a session starts (so what is
        remembered is what was actually flown, not what was typed and then
        abandoned) and on close."""
        save_prefs({
            "backend": self.backend_var.get(),
            "steering": self.steering_var.get(),
            "course": self.course_var.get(),
            "mount": self.mount_var.get(),
            "mode": self.mode_var.get(),
            "section": self.section_var.get(),
            "regime": self.regime_var.get(),
            "policy": _policy_name(self.policy_weights_var.get()),
            "plan_tick_s": self.plan_tick_var.get(),
            "k_p": self.k_p_var.get(),
            "k_lead": self.k_lead_var.get(),
            "pitch_sign": self.pitch_sign_var.get(),
            "ensemble_decay": self.ensemble_decay_var.get(),
            "ensemble_max": self.ensemble_max_var.get(),
            "dry_run": self.dry_run_var.get(),
            "speed_rule": self.speed_rule_var.get(),
            "fresh_only": self.fresh_only_var.get(),
            "execution": self.execution_var.get(),
            "latency_compensate": self.latency_comp_var.get(),
            "ensemble": self.ensemble_var.get(),
        })

    def _autosize(self) -> None:
        """Fit the window to its widgets instead of a hardcoded size.

        `update_idletasks` first, because requested sizes are only meaningful
        after geometry propagation has run; without it every widget reports 1x1
        and the window collapses."""
        self.root.update_idletasks()
        w = max(self.root.winfo_reqwidth(), 720)
        h = self.root.winfo_reqheight() + 160          # room for the log to grow
        w = min(w, self.root.winfo_screenwidth() - 80)
        h = min(h, self.root.winfo_screenheight() - 80)
        self.root.geometry(f"{w}x{h}")
        self.root.minsize(720, min(560, h))

    def _row(self, parent, row: int, label: str, widget) -> list:
        """Returns the row's widgets so `_show_steering_fields` can hide a
        row that the selected steering mode does not use."""
        lab = tk.Label(parent, text=label, font=("monospace", 10), fg=_FG_DIM, bg=_BG)
        lab.grid(row=row, column=0, sticky="w", pady=2)
        widget.grid(row=row, column=1, sticky="ew", pady=2, padx=(8, 0))
        return [lab, widget]

    def _show_steering_fields(self) -> None:
        """Only show arguments the selected mode actually uses - k_p/k_lead
        mean nothing to a policy, plan-tick means nothing to pursuit, and the
        detector panels are the pursuit pipeline's, not the policy's (a
        policy's detectors come from its own stage, see
        `policy.live.build_feature_runtime`)."""
        policy = self.steering_var.get() == "policy"
        for rows, wanted in ((self._policy_rows, policy), (self._pursuit_rows, not policy)):
            for widgets in rows:
                for w in widgets:
                    w.grid() if wanted else w.grid_remove()
        # re-pack in declaration order so hiding one never reshuffles the rest
        for cb, _ in self._all_checks:
            cb.pack_forget()
        for cb, policy_only in self._all_checks:
            if policy or not policy_only:
                cb.pack(fill="x", anchor="w")
        for panel in (self.detector_panel, self.fallback_panel):
            panel.frame.pack_forget()
            if not policy:
                panel.frame.pack(fill="x", padx=8, pady=(0, 4))
        repaint_now(self.root)

    def _on_stage_change(self) -> None:
        """Stage sets the default folder for everything: both detector
        panels and the policy weights. Deliberately re-points the *defaults*
        only - a path typed by hand is left alone."""
        stage = self.stage_var.get()
        set_active_stage(stage)
        for panel in (self.detector_panel, self.fallback_panel):
            panel.stage = stage
            panel.head_path_var.set(str(default_model("head", stage)))
            panel.yolo_weights_var.set(str(default_model("yolo", stage)))
            panel.centroids_var.set(str(labels_path(stage, "dino_centroids.npz")))
        self.policy_weights_var.set(str(default_model("policy", stage)))
        self._render_stage_note()

    def _render_stage_note(self) -> None:
        stage = self._stages.get(self.stage_var.get())
        if stage is None:
            self._stage_note.configure(text="")
            return
        heads = [c for c in CLASSES
                 if model_path(f"dino_head_{c}.pt", stage.name).exists()]
        detail = f"{len(heads)}-class heads ({', '.join(heads)})" if heads else "single-class"
        warn = "  [archived]" if stage.status == "archived" else ""
        self._stage_note.configure(text=f"{detail}{warn}",
                                    fg="#e0a040" if stage.status == "archived" else _FG_DIM)

    def _browse_policy(self) -> None:
        from tkinter import filedialog
        # `*.pt` first, not `policy_*.pt`: the dialog opens in `policies/`,
        # where everything IS a policy, and a name filter hid all 14
        # perception_v2 checkpoints (`v2_*.pt`) behind a second dropdown
        # entry nobody would think to change (2026-08-26).
        path = filedialog.askopenfilename(
            initialdir=str(kind_dir("policy", self.stage_var.get())),
            filetypes=[("policy checkpoint", "*.pt")])
        if path:
            self.policy_weights_var.set(_policy_name(path))

    # -- record dir auto-naming ---------------------------------------------
    # "live_<primary>_<fallback-if-any>_<n>" - regenerated whenever the
    # detector/fallback selection changes, but only overwrites the field if
    # it still holds the last auto-suggested value (or is empty) - once the
    # user types their own name, autonaming backs off rather than clobbering it.

    @staticmethod
    def _weights_stem(panel: DetectorConfigPanel) -> str | None:
        kind = panel.kind_var.get()
        if kind == "trained":
            path_str = panel.head_path_var.get().strip()
        elif kind == "yolo":
            path_str = panel.yolo_weights_var.get().strip()
        else:
            return None
        return Path(path_str).stem if path_str else None

    def _plan_fields(self) -> dict:
        """The plan registration for this flight, or `{}` when no course is
        set. Empty is legitimate: a scratch flight nobody wants registered."""
        course = normalize_name(self.course_var.get().strip())
        if not course:
            return {}
        out = {"course": course,
               "mount": normalize_name(self.mount_var.get().strip()),
               "section": self.section_var.get().strip(),
               "mode": self.mode_var.get().strip().lower()}
        regime = self.regime_var.get().strip()
        if regime:
            out["regime"] = regime
        return out

    def _register_in_plan(self, run_hint: str) -> None:
        """Append this recording's row to the course plan.

        Written as raw JSON rather than through `plan.save_plan`, which
        rebuilds every row from `PlanEntry` and would drop the keys the file
        already carries beyond it (`kind`, `policy`, and now `regime` — all
        listed in `plan.EDITABLE_FIELDS`). Appending touches one row and
        leaves the other 54 exactly as they are.
        """
        fields = self._plan_fields()
        if not fields:
            return
        if not plannable(run_hint):
            # An eval flight is a measurement, not a plan row (plan.PLAN_EXCLUDED).
            # The recording still happens and still carries its manifest.
            self._log(f"{run_hint} is an eval flight - not registered in the plan")
            return
        try:
            rows = json.loads(DEFAULT_PLAN_PATH.read_text())
            if any(r.get("run_hint") == run_hint for r in rows):
                self._log(f"plan already has a row for {run_hint}")
                return
            row = {**fields, "run_hint": run_hint,
                   "policy": _policy_name(self.policy_weights_var.get())}
            rows.append(row)
            DEFAULT_PLAN_PATH.write_text(json.dumps(rows, indent=2) + "\n")
            self._log(f"registered {run_hint} in {DEFAULT_PLAN_PATH} "
                      f"({fields['course']} / {fields['mode']} / {fields['section']}"
                      f"{' / ' + fields['regime'] if 'regime' in fields else ''})")
        except (OSError, ValueError) as exc:
            # A recording that happened must not be lost because its
            # bookkeeping failed - say so and leave the episode alone.
            self._log(f"could not register {run_hint} in the plan: {exc}", error=True)

    def _suggest_record_dir(self) -> None:
        # With a course set, the name is the atlas one the registry and the
        # label view expect (`{generation}_{course}_{mode}_{section}{n}`),
        # numbered past every plan row AND every directory on disk. Typing it
        # by hand is how `g6_wildStalom_default_eval` lost its `1`.
        fields = self._plan_fields()
        if fields:
            try:
                suggestion = next_run_hint(fields["course"], fields["mode"],
                                           fields["section"],
                                           recorded=recorded_runs(EPISODES_ROOT))
            except ValueError as exc:
                self._log(f"cannot generate a name: {exc}", error=True)
                return
            current = self.record_dir_var.get()
            if current in ("", self._last_suggested_record_dir):
                self.record_dir_var.set(suggestion)
                self._last_suggested_record_dir = suggestion
            return
        if self.steering_var.get() == "policy":
            stem = Path(self.policy_weights_var.get().strip()).stem
            if not stem:
                return
            # avoid "live_policy_policy_..." when the stem already says policy
            base = f"live_{stem}" if stem.startswith("policy") else f"live_policy_{stem}"
        else:
            primary = self._weights_stem(self.detector_panel)
            if primary is None:
                return
            fallback = self._weights_stem(self.fallback_panel)
            base = "_".join(["live", primary, *([fallback] if fallback else [])])
        n = 1
        while (EPISODES_ROOT / f"{base}_{n}").exists():
            n += 1
        suggestion = f"{base}_{n}"          # a NAME, not a path
        current = self.record_dir_var.get()
        if current in ("", self._last_suggested_record_dir):
            self.record_dir_var.set(suggestion)
        self._last_suggested_record_dir = suggestion

    def _log(self, msg: str, error: bool = False) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", msg + "\n")
        if error:
            start = self.log.index("end-2l")
            self.log.tag_add("err", start, "end-1l")
            self.log.tag_configure("err", foreground=_FAIL)
        self.log.see("end")
        self.log.configure(state="disabled")

    # -- connect / disconnect --------------------------------------------

    def _on_connect(self) -> None:
        self.connect_btn.configure(state="disabled")
        self.conn_status.configure(text="connecting - answer the picker if it appears ...",
                                    fg=_FG_DIM)
        backend = self.backend_var.get()

        def worker() -> None:
            grabber = None
            try:
                grabber = make_grabber(backend, None)
                monitor = LiveInputMonitor(toggle_key_code=_TOGGLE_KEY_CODE, start_armed=False)
            except BaseException as exc:  # noqa: BLE001 - surfaced to the UI thread
                # Close a half-built connection rather than leaking it. The
                # grabber holds a portal screen-cast session, and a leaked one
                # is what "capture STALLED - the screen-cast source is
                # probably gone" looks like two retries later.
                if grabber is not None:
                    _close_quietly(grabber)
                self._q.put(("connect_error", f"{type(exc).__name__}: {exc}"))
                return
            self._q.put(("connected", (grabber, monitor, backend)))

        self._connect_thread = threading.Thread(target=worker, daemon=True)
        self._connect_thread.start()

    def _on_disconnect(self) -> None:
        # `_session_alive`, not `is not None`: a dead handle is not a running
        # session, and believing it is what left Disconnect refusing forever.
        if self._session_alive():
            self._log("stop the current session before disconnecting", error=True)
            return
        # Teardown must complete even if one close raises. It used to be two
        # bare calls followed by the button updates, so a grabber that threw
        # on close left the monitor open, the buttons untouched and the app
        # in a state with no way forward.
        for name, resource in (("input monitor", self.monitor), ("grabber", self.grabber)):
            err = _close_quietly(resource)
            if err is not None:
                self._log(f"{name} failed to close cleanly: {err}", error=True)
        self.grabber = None
        self.monitor = None
        self.connect_btn.configure(state="normal")
        self.disconnect_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled")
        self.speed_btn.configure(state="disabled")
        self.conn_status.configure(text="not connected", fg=_FG_DIM)
        self._log("disconnected")

    # -- start / stop --------------------------------------------------------

    def _safely(self, action) -> None:
        """Run a button callback so a failure inside it cannot wedge the UI.

        The third wedge class, and the one neither of the other two guards
        catches. `_on_start` disables Start, then does half a dozen more
        things - saving prefs, formatting a log line, reading widget state -
        before `_start_session_thread` ever runs. An exception anywhere in
        that gap leaves Start disabled with NO thread to reap, which the
        backstop below cannot see as a dead session because there is no
        session at all. Tk's own behaviour here is to print the traceback to
        a stderr the app does not show and carry on, so the user gets a dead
        button and no message.
        """
        try:
            action()
        except Exception as exc:  # noqa: BLE001 - a button must not kill the app
            self._log(f"{getattr(action, '__name__', action)} failed: "
                      f"{type(exc).__name__}: {exc}", error=True)
            if not self._session_alive():
                self._finish_session()          # unstick Start / Stop

    def _session_alive(self) -> bool:
        """True only if the session thread is REALLY still running.

        The handle alone is not evidence, and every gate in this app used to
        treat it as though it were. A worker that died without queueing a
        terminal message left `_session_thread` set for the rest of the
        process's life, which made Start stay disabled AND Disconnect refuse
        - the wedge the user hit after a "weights not found". A dead handle
        is cleared here rather than believed."""
        thread = self._session_thread
        if thread is not None and not thread.is_alive():
            self._session_thread = None
            self._stop_event = None
        return self._session_thread is not None

    def _start_session_thread(self, worker) -> None:
        """Run a session worker with a GUARANTEED terminal message.

        The rule this enforces: between "Start pressed" and "session over"
        the UI thread must hear exactly one ending, whatever happens on the
        worker. Before it, each worker guarded only the part that was
        expected to fail - `build_detector` / `load_policy` - and everything
        after the `except` ran bare. `UInputActuator(COUNTS_PER_DEGREE)` sat
        in that gap on both paths, and it raises on a `/dev/uinput`
        permission problem: the thread then died with its traceback going to
        a stderr the UI never shows, nothing was queued, and the app was
        stuck with Start disabled and Disconnect refusing.

        `BaseException`, not `Exception`: a worker killed by anything at all
        still has to report, and several of the new v2 load-time checks were
        one refactor away from being `SystemExit` (they are `ValueError` now,
        but the guarantee should not depend on that)."""
        def run() -> None:
            try:
                worker()
            except BaseException as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("session_error", f"{type(exc).__name__}: {exc}"))
            finally:
                # The single owner of the running -> idle transition. Queued
                # in a `finally` so it survives an early `return`, an
                # exception, and a handler that raised on the way past.
                self._q.put(("session_ended", None))

        self._session_thread = threading.Thread(target=run, daemon=True)
        self._session_thread.start()

    def _on_start(self) -> None:
        if self._session_alive():
            self._log("a session is already running - press Stop first", error=True)
            return
        if self.steering_var.get() == "policy":
            self._on_start_policy()
            return
        try:
            config = self.detector_panel.get_config()
        except ValueError as exc:
            self._log(str(exc), error=True)
            return
        if config["kind"] not in ("trained", "yolo"):
            self._log("live control needs a 'trained' or 'yolo' detector, not "
                      f"{config['kind']!r}", error=True)
            return
        try:
            fallback_config = self.fallback_panel.get_config()
        except ValueError as exc:
            self._log(f"fallback: {exc}", error=True)
            return
        if fallback_config["kind"] not in ("none", "trained", "yolo"):
            self._log("fallback detector must be 'none', 'trained', or 'yolo', not "
                      f"{fallback_config['kind']!r}", error=True)
            return
        try:
            k_p = float(self.k_p_var.get())
            k_lead = float(self.k_lead_var.get())
        except ValueError:
            self._log("k_p/k_lead must be numbers", error=True)
            return
        pitch_sign = float(self.pitch_sign_var.get())
        dry_run = self.dry_run_var.get()
        fresh_only = self.fresh_only_var.get()

        record_dir_str = self.record_dir_var.get().strip()
        # a NAME, not a path (2026-08-24): typing a full directory every run
        # was noise, and every recording belongs under data/episodes anyway.
        # An explicit path is still honoured if one is pasted in.
        record_dir = _record_dir_for(record_dir_str) if record_dir_str else None
        self._last_record_dir = record_dir
        if record_dir is not None and record_dir.exists() and any(record_dir.iterdir()):
            self._log(f"{record_dir} already exists and is not empty - refusing to overwrite",
                      error=True)
            return
        # Before the session, never during it: the frame write is inline in the
        # control loop, so a full disk stalls capture mid-race (disk_guard).
        if record_dir is not None:
            short = check_free(record_dir.parent)
            if short:
                self._log(f"REFUSING TO START - {short}", error=True)
                return
        # Say so loudly. "Blank = don't record" is the documented behaviour and
        # the field starts blank, so the default outcome of pressing Start is
        # silently keeping nothing - and a live flight cannot be recovered
        # afterwards the way a training run can be re-run.
        if record_dir is None:
            self._log("NOT RECORDING - record dir is blank; press 'gen' before Start "
                      "to keep this session", error=True)
        else:
            self._log(f"recording -> {record_dir}")

        has_fallback = fallback_config["kind"] != "none"
        manifest_extra = {
            "kind": "live_control", "detector": config["kind"],
            "weights": str(config.get("head_path") or config.get("weights_path")),
            "fallback_detector": fallback_config["kind"] if has_fallback else None,
            "fallback_weights": str(fallback_config.get("head_path")
                                     or fallback_config.get("weights_path")) if has_fallback else None,
            "steering": "pursuit",
            "k_p": k_p, "k_lead": k_lead, "steer_on_fresh_detection_only": fresh_only,
            "backend": self.backend_var.get(), "dry_run": dry_run,
            # `pitch_sign` was PASSED to run_live_control and never recorded
            # (2026-08-26) - a flight flown with the sign flipped was
            # indistinguishable afterwards from one that was not. The other
            # three are the same additions the policy path gained.
            "pitch_sign": pitch_sign,
            "counts_per_degree": COUNTS_PER_DEGREE,
            "toggle_key": _TOGGLE_KEY_NAME,
            "record_on_arm": True,
            "recording": str(record_dir) if record_dir else "",
            "addon_version": addon_version(), "git_sha": git_sha(),
            **{k: v for k, v in config.items() if k not in ("kind", "head_path", "weights_path")},
        }

        self._save_prefs()
        # Pursuit's whole configuration is known synchronously - there is no
        # checkpoint to open - so the block goes out at Start rather than
        # from the worker.
        self._announce_flight(dict(manifest_extra))
        self.start_btn.configure(state="disabled")
        self.speed_btn.configure(state="disabled")
        self.session_status.configure(text="loading detector ...", fg=_FG_DIM)
        fallback_str = f" -> fallback={manifest_extra['fallback_detector']}" if has_fallback else ""
        self._log(f"starting -> detector={config['kind']} weights={manifest_extra['weights']}"
                   f"{fallback_str}"
                   f"{'  [DRY RUN - nothing is injected]' if dry_run else ''}")

        self._stop_event = threading.Event()
        stop_event = self._stop_event
        grabber, monitor = self.grabber, self.monitor

        def worker() -> None:
            try:
                detector = build_detector(config)
                if has_fallback:
                    detector = FallbackDetector(detector, build_detector(fallback_config))
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("detector_error", str(exc)))
                return
            tracker = Tracker()
            pursuit = PurePursuit(k_p=k_p, k_lead=k_lead)
            # Inside the guard: `UInputActuator` opens /dev/uinput and raises
            # on a permission problem, which used to kill the thread silently.
            actuator = (LoggingActuator() if dry_run else
                        UInputActuator(COUNTS_PER_DEGREE, abilities=False))
            self._q.put(("started", None))
            manifest = run_live_control(
                grabber, monitor, detector, tracker, pursuit, actuator,
                pitch_sign=pitch_sign, steer_on_fresh_detection_only=fresh_only,
                record_dir=record_dir, record_manifest_extra=manifest_extra,
                stop_event=stop_event, status_interval_s=1.0,
                on_status=lambda s: self._q.put(("status", s)),
                on_log=lambda msg: self._q.put(("log", msg)),
            )
            self._q.put(("session_done", manifest))

        self._start_session_thread(worker)

    def _on_start_policy(self) -> None:
        """Chunked-BC steering (mountnav.policy) - no detector/tracker/pursuit
        involved; the detector panels are ignored entirely in this mode."""
        ref = _policy_name(self.policy_weights_var.get())
        self.policy_weights_var.set(ref)
        try:
            weights = model_from_ref(ref, self.stage_var.get()) if ref else Path("")
        except ValueError:
            weights = Path("")
        if not weights.is_file():
            self._log(f"policy weights not found: {weights}", error=True)
            return
        try:
            plan_tick_s = float(self.plan_tick_var.get())
            if plan_tick_s <= 0:
                raise ValueError
        except ValueError:
            self._log("plan tick s must be a positive number", error=True)
            return
        pitch_sign = float(self.pitch_sign_var.get())
        dry_run = self.dry_run_var.get()
        chunked = self.execution_var.get() == "chunked"
        speed_rule = bool(self.speed_rule_var.get())
        latency_compensate = self.latency_comp_var.get()
        ensemble = self.ensemble_var.get()
        try:
            ensemble_decay = float(self.ensemble_decay_var.get())
            ensemble_max = int(self.ensemble_max_var.get())
        except ValueError:
            self._log("ensemble decay must be a number and max plans an integer",
                      error=True)
            return

        record_dir_str = self.record_dir_var.get().strip()
        # a NAME, not a path (2026-08-24): typing a full directory every run
        # was noise, and every recording belongs under data/episodes anyway.
        # An explicit path is still honoured if one is pasted in.
        record_dir = _record_dir_for(record_dir_str) if record_dir_str else None
        self._last_record_dir = record_dir
        if record_dir is not None and record_dir.exists() and any(record_dir.iterdir()):
            self._log(f"{record_dir} already exists and is not empty - refusing to overwrite",
                      error=True)
            return
        # Before the session, never during it: the frame write is inline in the
        # control loop, so a full disk stalls capture mid-race (disk_guard).
        if record_dir is not None:
            short = check_free(record_dir.parent)
            if short:
                self._log(f"REFUSING TO START - {short}", error=True)
                return
        # Say so loudly. "Blank = don't record" is the documented behaviour and
        # the field starts blank, so the default outcome of pressing Start is
        # silently keeping nothing - and a live flight cannot be recovered
        # afterwards the way a training run can be re-run.
        if record_dir is None:
            self._log("NOT RECORDING - record dir is blank; press 'gen' before Start "
                      "to keep this session", error=True)
        else:
            self._log(f"recording -> {record_dir}")

        # The manifest is the ONLY durable record of what a flight was - every
        # conclusion is re-derived from it later, and it is how the ev4
        # `ensemble_decay` confound was eventually found. `verify_manifest`
        # checks it against `flight_config.FIELDS` below, so a setting cannot
        # be shown in the log and then missing from the record.
        #
        # `None` for an inactive knob is deliberate and not the same as
        # absent: it says the value had no effect this flight, which is what
        # makes a later diff of two manifests readable.
        manifest_extra = {
            "kind": "live_policy", "steering": "policy",
            # Steering and recording ran only inside a race (2026-09-16).
            "in_race_gate": True,
            # The same fields the plan row gets, so `audit_episodes` can check
            # the episode against its row instead of skipping both as unknown.
            **self._plan_fields(),
            "policy": ref, "policy_weights": str(weights),
            "plan_tick_s": plan_tick_s, "pitch_sign": pitch_sign,
            "execution": "chunked" if chunked else "single_step",
            "latency_compensate": latency_compensate if chunked else None,
            "temporal_ensemble": ensemble if chunked else None,
            "ensemble_decay": ensemble_decay if (chunked and ensemble) else None,
            "ensemble_max_plans": ensemble_max if (chunked and ensemble) else None,
            "backend": self.backend_var.get(), "dry_run": dry_run,
            # Added 2026-08-26. `counts_per_degree` is V7's measured
            # 0.1253 deg/count and converts every command into real mouse
            # motion, so a flight flown after a sensitivity change is not
            # comparable to one before it - and nothing recorded it. The arm
            # key and the arm-gated recording rule are the other two settings
            # that shape what an episode CONTAINS.
            "counts_per_degree": COUNTS_PER_DEGREE,
            "toggle_key": _TOGGLE_KEY_NAME,
            "record_on_arm": True,
            "recording": str(record_dir) if record_dir else "",
            "addon_version": addon_version(), "git_sha": git_sha(),
        }

        self._save_prefs()
        self.start_btn.configure(state="disabled")
        self.speed_btn.configure(state="disabled")
        self.session_status.configure(text="loading policy ...", fg=_FG_DIM)
        # dry run is called out because it is now REMEMBERED across restarts
        # (`actuation.prefs`): a checkbox left on last night must not be able
        # to make tonight's flight quietly inject nothing.
        self._log(f"starting -> steering=policy weights={weights} plan_tick_s={plan_tick_s}"
                  f"{'  [DRY RUN - nothing is injected]' if dry_run else ''}")

        self._stop_event = threading.Event()
        stop_event = self._stop_event
        grabber, monitor = self.grabber, self.monitor

        def worker() -> None:
            try:
                device = default_device()
                policy = load_policy(weights).to(device)
                policy.eval()
                feature_runtime = None
                if policy.kind in ("vector", "hybrid"):
                    # vector/hybrid read detections+telemetry: load the same
                    # detector stack the training features came from (fixed,
                    # not the UI panels - train/live inputs must match).
                    #
                    # WHICH stack is decided by the checkpoint, not here:
                    # `build_feature_runtime` dispatches on its meta and a
                    # perception_v2 policy resolves its detectors from the
                    # `detections` variant it was trained on, weights
                    # included. Naming a stack in this message was stale
                    # (it still said "yolo_nano_full + dino_mlp_full", two
                    # mvp-stage checkpoints, long after the hybrid stage
                    # replaced them) - the builder now says what it loaded.
                    gen = perception_generation(policy.meta)
                    self._q.put(("log", f"policy kind={policy.kind} "
                                        f"perception={gen} - loading its "
                                        f"detector stack ..."))
                    # detectors follow the POLICY's own stage, not the UI's:
                    # a policy fed a sensor it never trained against is being
                    # given a different input distribution, which fails
                    # confusingly rather than obviously
                    feature_runtime = build_feature_runtime(
                        policy, device, on_log=lambda m: self._q.put(("log", m)))
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                # Every v2 load-time guard lands here: a missing
                # `data/detections/<variant>/meta.json`, gate columns that no
                # longer resolve to the stored indices, normalization on a
                # gate column. They stay hard errors - but the message names
                # the class as well as the text, because "ValueError: gate
                # columns disagree" and "FileNotFoundError: no .../meta.json"
                # want different fixes.
                self._q.put(("policy_error", f"{type(exc).__name__}: {exc}"))
                return
            manifest_extra["horizon"] = policy.horizon
            manifest_extra["policy_kind"] = policy.kind
            if feature_runtime is not None:
                # What the policy actually saw, recorded with the episode.
                # `feature_detectors` used to be the literal string
                # "yolo_nano_full+dino_mlp_full" regardless of what was
                # loaded, so every recorded flight asserted a sensor nobody
                # had checked. v2 runtimes carry a real provenance block
                # (variant, SelectParams, weight paths, and any md5 drift
                # from the observation set); v1 keeps its FeatureConfig.
                manifest_extra["feature_config"] = policy.meta.get("feature_config")
                provenance = getattr(feature_runtime, "provenance", None) or {}
                manifest_extra["feature_provenance"] = provenance or None
                # Lift the fields a comparison actually reads to the TOP of
                # the manifest. They exist inside `feature_provenance` too,
                # but "which gate did that flight use" should not require
                # knowing which nested dict to open - the ev4 confound took
                # hours partly because the answer was one level down.
                for key in ("perception", "detections", "gate", "gate_alpha",
                            "gate_tau", "sensor_mismatches"):
                    if key in provenance:
                        manifest_extra[key] = provenance[key]
            manifest_extra.setdefault("perception", "none")
            missing = verify_manifest(manifest_extra)
            if missing:
                self._q.put(("log", f"manifest is missing {missing} - the "
                                    f"flight will still run, but this is a "
                                    f"provenance gap worth fixing"))
            self._q.put(("flight_config", dict(manifest_extra)))
            # Inside the guard: `UInputActuator` opens /dev/uinput and raises
            # on a permission problem. It sat between the two `try` blocks,
            # so that failure killed the worker with nothing queued - Start
            # disabled, Stop disabled, Disconnect refusing. That gap is what
            # `_start_session_thread` now closes for the whole body.
            # A fresh controller per session; `abilities=` follows it, so a
            # flight without the rule never hotplugs a virtual keyboard.
            speed_controller = SpeedController() if speed_rule else None
            actuator = (LoggingActuator() if dry_run else
                        UInputActuator(COUNTS_PER_DEGREE, abilities=speed_rule))
            self._q.put(("started", None))
            if speed_rule and not chunked:
                # Only the chunked runner takes a controller. Failing loudly
                # beats a flight the user believes had the rule on.
                self._q.put(("log", "speed rule is only wired into chunked "
                                    "execution - running WITHOUT it"))
                speed_controller = None
            runner = run_chunked_policy_control if chunked else run_policy_control
            extra = ({"latency_compensate": latency_compensate,
                      "ensemble": ensemble,
                      "ensemble_decay": ensemble_decay,
                      "ensemble_max_plans": ensemble_max,
                      "speed_controller": speed_controller} if chunked else {})
            # In the manifest, not just the log: "did this flight have a second
            # actor pressing abilities" is not answerable after the fact from
            # anything else, and an unanswerable provenance question is what
            # `ensemble_decay` already cost this project once.
            # A NEW name, never a rebind of `manifest_extra`. Assigning to it
            # anywhere in this function makes it local for the whole function,
            # so the `flight_config` read further up hits an unassigned local
            # and every policy flight dies with UnboundLocalError (2026-08-27).
            flight_extra = dict(manifest_extra)
            flight_extra["speed_rule"] = bool(speed_controller is not None)
            # `speed_rule: true` alone is not provenance: on 2026-08-27 the
            # flights either side of a `slow_rearm_s` change were separable
            # only by file timestamp, and were recovered by replaying the rule
            # against their own telemetry - which works only because THIS
            # config happens to be a pure function of it, and will not work
            # for the next knob. The whole config by `asdict`, so a new field
            # cannot be forgotten. Same key the speed-test session writes.
            flight_extra["speed_config"] = (
                asdict(speed_controller.config) if speed_controller is not None
                else None)
            # The session itself must be guarded, not just the setup above.
            # 2026-08-24: a dead portal stream makes grab() raise PortalError
            # after 10s; that escaped this thread, so no "session_done" was
            # ever queued and the UI sat in "recording" forever with Stop
            # doing nothing - while the real cause never reached the log.
            manifest = runner(
                grabber, monitor, policy, actuator,
                device=device, pitch_sign=pitch_sign, plan_tick_s=plan_tick_s,
                feature_runtime=feature_runtime,
                record_dir=record_dir, record_manifest_extra=flight_extra,
                stop_event=stop_event, status_interval_s=1.0,
                on_status=lambda s: self._q.put(("status", s)),
                on_log=lambda msg: self._q.put(("log", msg)),
                **extra,
            )
            self._q.put(("session_done", manifest))

        self._start_session_thread(worker)

    def _on_start_speed_test(self) -> None:
        """The rule-based speed controller, alone, against the live game.

        No detector is built, no policy is loaded and nothing steers: the
        human flies and `SpeedController` presses ability keys off telemetry
        only. That is the entire point - it isolates the rule, so a live
        misfire can only be the rule or the key injection
        (`mountnav.actuation.speed_session`'s docstring has the full
        reasoning). It reuses Stop, `session_status` and the whole session
        state machine unchanged, including the record field and its review
        prompt: with the rule active the human's own flying is exactly the
        clean demonstration data the next policy generation trains on, so
        these sessions record like any other (2026-08-27)."""
        if self._session_alive():
            self._log("a session is already running - press Stop first", error=True)
            return
        dry_run = self.dry_run_var.get()

        record_dir_str = self.record_dir_var.get().strip()
        # a NAME, not a path (2026-08-24): typing a full directory every run
        # was noise, and every recording belongs under data/episodes anyway.
        # An explicit path is still honoured if one is pasted in.
        record_dir = _record_dir_for(record_dir_str) if record_dir_str else None
        # Whatever this ends up being, it must be set BEFORE the session
        # starts: a stale dir from the previous flight would otherwise open
        # that flight's review dialog when this session ends.
        self._last_record_dir = record_dir
        if record_dir is not None and record_dir.exists() and any(record_dir.iterdir()):
            self._log(f"{record_dir} already exists and is not empty - refusing to overwrite",
                      error=True)
            return
        # Same warning as every other Start, for the same reason: "blank =
        # don't record" is the documented behaviour, the field starts blank,
        # and a live flight cannot be re-run afterwards.
        if record_dir is None:
            self._log("NOT RECORDING - record dir is blank; press 'gen' before Start "
                      "to keep this session", error=True)
        else:
            self._log(f"recording -> {record_dir}")

        # `speed_config` itself is written by the session from the controller
        # it was handed - the one place that cannot disagree with the rule
        # that actually flew. Everything here is what the SESSION knows and
        # the controller does not.
        manifest_extra = {
            "kind": "speed_test", "steering": "human",
            "detector": None, "policy": None,
            "backend": self.backend_var.get(), "dry_run": dry_run,
            "counts_per_degree": COUNTS_PER_DEGREE,
            "toggle_key": _TOGGLE_KEY_NAME,
            "recording": str(record_dir) if record_dir else "",
            "addon_version": addon_version(), "git_sha": git_sha(),
        }

        self.start_btn.configure(state="disabled")
        self.speed_btn.configure(state="disabled")
        self.session_status.configure(text="speed test - starting ...", fg=_FG_DIM)
        self._log("starting SPEED TEST -> telemetry only; no detector, no policy, "
                  "nothing steers - the rule only presses ability keys"
                  f"{'  [DRY RUN - nothing is injected]' if dry_run else ''}")

        self._stop_event = threading.Event()
        stop_event = self._stop_event
        grabber, monitor = self.grabber, self.monitor

        def worker() -> None:
            # A FRESH controller every session: its timers are keyed on
            # perf_counter and a reused one would carry a cooldown, an
            # impact hold or a ground timer across a gap it cannot see.
            # `require_in_race=False`: this mode exists to check the four
            # behaviours in-game, and the `in_race` gate is the first thing
            # `decide` returns on — it would make the button do nothing at all
            # unless a race were queued. Real flights keep the gate.
            controller = SpeedController(SpeedControlConfig(require_in_race=False))
            # Inside `_start_session_thread`'s guard, like every other
            # session: `UInputActuator` opens /dev/uinput and raises on a
            # permission problem.
            #
            # The ONLY site that needs `abilities=True` — this mode exists to
            # press keys. Every steering session opts out, because a virtual
            # keyboard hotplugging makes the game re-enumerate input.
            actuator = (LoggingActuator() if dry_run else
                        UInputActuator(COUNTS_PER_DEGREE, abilities=True))
            self._q.put(("started", None))
            manifest = run_speed_test(
                grabber, monitor, controller, actuator,
                record_dir=record_dir, record_manifest_extra=manifest_extra,
                stop_event=stop_event, status_interval_s=1.0,
                on_status=lambda s: self._q.put(("speed_status", s)),
                on_log=lambda msg: self._q.put(("log", msg)),
            )
            # `None` when nothing was recorded, and `_prompt_review` returns
            # on a falsy manifest - so an unrecorded session still ends
            # through the same handler without asking how a non-flight flew.
            self._q.put(("session_done", manifest))

        self._start_session_thread(worker)

    def _on_stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        self.stop_btn.configure(state="disabled")
        self.session_status.configure(text="stopping ...", fg=_FG_DIM)

    # -- main-thread poll loop --------------------------------------------

    def _poll(self) -> None:
        """Drain the worker queue, then check the session is really alive.

        Two structural fixes over the original three-line version, both about
        the same failure: this loop is the ONLY thing that can move the UI
        out of "running", so anything that stops it stops the app.

        1. **A handler that raises no longer kills the loop.** The `after`
           re-arm used to sit after the `try`, so one exception inside
           `_handle` - a review dialog that threw, an unreadable review log -
           meant `_poll` was never scheduled again and no worker message was
           ever processed for the rest of the session. Re-arming lives in a
           `finally` now and each handler is guarded on its own.
        2. **A dead thread is noticed even if its message never arrives.**
        """
        try:
            while True:
                try:
                    kind, payload = self._q.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle(kind, payload)
                except Exception as exc:  # noqa: BLE001 - never kill the loop
                    self._log(f"internal error handling {kind!r}: "
                              f"{type(exc).__name__}: {exc}", error=True)
            self._reap_dead_session()
        finally:
            if not self._closing:
                self.root.after(_POLL_MS, self._poll)

    def _reap_dead_session(self) -> None:
        """Restore the UI when the session thread is gone without saying so.

        `_start_session_thread`'s `finally` covers every exception, so this
        is the backstop for the message never arriving at all - a handler
        that raised before the transition, a queue put that failed, a thread
        killed hard enough that `finally` did not run. Cheap insurance
        against a class of bug rather than a known instance, because the cost
        of being wrong here is an evening of flights lost to a dead window.

        Two consecutive polls, not one: in the normal case the terminal
        message is queued and only THEN does the thread exit, so a single
        check can see a dead thread whose message has not been drained yet
        and call it lost. By the second poll the queue has been drained
        again, so silence really is silence.
        """
        if self._session_thread is None:
            self._session_dead_polls = 0
            # Locked form, no session, no thread: a UI callback died between
            # disabling Start and launching the worker. `_safely` catches
            # that at the source; this is the same repair applied from the
            # outside, so the class is closed even for a path that predates
            # or escapes the wrapper. Both run on the UI thread inside one
            # callback, so no poll can observe the legitimate window between
            # the two.
            if self.grabber is not None and str(self.start_btn.cget("state")) == "disabled":
                self._log("Start was left disabled with nothing running - "
                          "restoring it", error=True)
                self._finish_session()
            return
        if self._session_thread.is_alive():
            self._session_dead_polls = 0
            return
        self._session_dead_polls += 1
        if self._session_dead_polls < 2:
            return
        self._log("session thread ended without reporting - restoring the UI",
                  error=True)
        self.session_status.configure(text="idle", fg=_FAIL)
        self.status_label.configure(text="")
        self._finish_session()

    def _handle(self, kind: str, payload) -> None:
        if kind == "connected":
            self.grabber, self.monitor, backend = payload
            self.conn_status.configure(text=f"connected ({backend})", fg=_ACCENT)
            self.connect_btn.configure(state="disabled")
            self.disconnect_btn.configure(state="normal")
            self.start_btn.configure(state="normal")
            self.speed_btn.configure(state="normal")
            self._log(f"connected ({backend})")
        elif kind == "connect_error":
            self.conn_status.configure(text="not connected", fg=_FAIL)
            self.connect_btn.configure(state="normal")
            self._log(f"connect failed: {payload}", error=True)
        elif kind == "detector_error":
            self._log(f"detector failed to load: {payload}", error=True)
            self.session_status.configure(text="idle", fg=_FAIL)
        elif kind == "policy_error":
            self._log(f"policy failed to load: {payload}", error=True)
            self.session_status.configure(text="idle", fg=_FAIL)
        elif kind == "flight_config":
            # Emitted from the worker, because half of this is only knowable
            # once the checkpoint is open. Handled here so the log write and
            # the prefs write both happen on the UI thread.
            self._announce_flight(payload)
        elif kind == "session_ended":
            # The ONE place a session goes back to idle. Every worker queues
            # this from a `finally`, so the transition cannot be skipped by an
            # early return or an exception, and it does not matter which of
            # the messages above arrived first (or at all).
            self._finish_session()
        elif kind == "started":
            self.stop_btn.configure(state="normal")
            self.session_status.configure(text="running - press F3 in-game to arm", fg=_ACCENT)
        elif kind == "log":
            self._log(str(payload))
        elif kind == "status":
            s = payload
            injected_str = f"  injected={s['injected']}" if s["injected"] is not None else ""
            # `rule` is present only when a `SpeedController` is attached
            # (chunked policy flights with the speed rule on). Absent, the
            # suffix is empty and the colour is the label's own default, so
            # the line is byte-identical to what every other mode prints.
            rule_str, rule_fg = format_rule_status(s.get("rule"))
            self.status_label.configure(
                text=f"{s['hz']:.1f}Hz  armed={s['armed']}  state={s['state']}  "
                     f"dyaw={s['dyaw']:.1f}  dpitch={s['dpitch']:.1f}{injected_str}"
                     f"{rule_str}",
                # Always set, never left to persist: a rule-on flight that
                # ended with SLOW un-armed would otherwise leave the next
                # flight's status line red for no reason.
                fg=rule_fg,
            )
        elif kind == "speed_status":
            # Same one-line shape as `status` above, with the speed rule's
            # inputs in place of the steering it does not command. `reason`
            # is `SpeedController.state.reason` and is the whole diagnostic
            # value of the mode - it says why a tick did or did not fire.
            s = payload
            speed = "  n/a" if s["speed"] is None else f"{s['speed']:5.1f}"
            last = (f"{s['last_ability']} {s['since_last_s']:.1f}s ago"
                    if s["last_ability"] else "none yet")
            counts = " ".join(f"{k}:{v}" for k, v in sorted(s["counts"].items())) or "-"
            self.status_label.configure(
                text=f"{s['hz']:.1f}Hz  armed={s['armed']}  speed={speed}  "
                     f"grounded={s['grounded']}  in_race={s['in_race']}  "
                     f"last={last}  [{counts}]  {s['reason']}"
            )
        elif kind == "session_error":
            self._log(f"session ended with an error: {payload}", error=True)
            self.session_status.configure(text="idle", fg=_FAIL)
            self.status_label.configure(text="")
        elif kind == "session_done":
            self.session_status.configure(text="idle", fg=_FG_DIM)
            self.status_label.configure(text="")
            # `session_ended` is already queued behind this one and owns the
            # transition, so a review dialog that throws cannot leave the UI
            # in "running" the way it could when the two were the same step.
            if self._last_record_dir is not None and self._last_record_dir.is_dir():
                self._register_in_plan(self._last_record_dir.name)
            self._prompt_review(payload)

    #: Fixed axes so reviews from different flights can be compared at all -
    #: free-form prose described different things every time (see
    #: docs/EVAL_PROTOCOL.md). Each is a dropdown you can also type into, so a
    #: flight that does not fit the options is still recordable rather than
    #: being forced into the nearest label.
    _FREE = "enter your judgement"
    # Only the free-text `notes` box is used (owner, 2026-09-10): the rubric
    # dropdowns were left at "enter your judgement" and wrote eight empty
    # lines into every review.txt. They are kept here, commented out, so the
    # axes can come back without being reinvented. With the tuple empty the
    # dialog shows the notes box alone; when and how it appears is unchanged.
    REVIEW_FIELDS: tuple = (
    #     # Two counts, not one: "gates passed" read equally as "flown through"
    #     # and "gone past" (2026-08-24), and a column that means the opposite
    #     # thing on different flights is worse than no column.
    #     ("gates_cleared", ("0", "1", "2", "3", "4", "5", "6+", "whole course")),
    #     ("gates_missed", ("0", "1", "2", "3", "4", "5", "6+")),
    #     ("yaw_aggression", ("too little", "about right", "too much")),
    #     ("close_range", ("worse than reference", "same", "better than reference")),
    #     ("no_detection", ("froze", "drifted straight", "turned to reacquire",
    #                       "spun / lost control")),
    #     # 2026-08-24: the multi-ring case is the one the coherence pass and the
    #     # two-class split exist for, and no earlier review axis captured it
    #     ("two_rings", ("decisive - commits to the right one",
    #                    "hesitates briefly then commits",
    #                    "oscillates between them",
    #                    "commits to the WRONG one")),
    #     ("opposite_steering", ("none", "occasional", "frequent")),
    #     ("unattended_finish", ("no", "close", "yes")),
    )

    def _prompt_review(self, manifest) -> None:
        """Ask how the model flew, straight after the run.

        Written next to the episode AND appended to one shared log: the
        per-episode copy travels with the data, the shared log is what you read
        to compare six flights."""
        if not manifest:
            return
        record_dir = self._last_record_dir
        if not record_dir:
            return
        answers = self._review_dialog(Path(record_dir).name)
        if answers is None:
            self._log("no review recorded")
            return
        self._write_review(Path(record_dir), answers)

    def _review_dialog(self, episode_name: str,
                       initial: dict | None = None) -> dict | None:
        """Modal review form: one independent dropdown per axis, all visible at
        once (no scrolling), each editable so a free-text judgement is always
        possible. Returns None if cancelled."""
        win = tk.Toplevel(self.root)
        win.title(f"Flight review - {episode_name}")
        win.configure(bg=_BG)
        win.transient(self.root)

        tk.Label(win, text=f"How did {episode_name} fly?", font=("monospace", 11, "bold"),
                 fg=_FG, bg=_BG, anchor="w").grid(row=0, column=0, columnspan=2,
                                                  sticky="w", padx=10, pady=(10, 6))
        vars_: dict[str, tk.StringVar] = {}
        for i, (field, options) in enumerate(self.REVIEW_FIELDS, start=1):
            tk.Label(win, text=field, font=("monospace", 10), fg=_FG_DIM, bg=_BG,
                     anchor="w").grid(row=i, column=0, sticky="w", padx=(10, 8), pady=3)
            pre = (initial or {}).get(field, "")
            v = tk.StringVar(value=pre if pre else self._FREE)
            vars_[field] = v
            # state="normal" (not readonly): pick an option OR type your own,
            # which makes it a text field and so needs the same paste/select
            # gestures as every other one
            cb = bind_text_editing(
                ttk.Combobox(win, textvariable=v, values=[self._FREE, *options],
                             width=max(34, max(len(o) for o in options) + 2)))
            cb.grid(row=i, column=1, sticky="ew", padx=(0, 10), pady=3)

        r = len(self.REVIEW_FIELDS) + 1
        tk.Label(win, text="notes", font=("monospace", 10), fg=_FG_DIM, bg=_BG,
                 anchor="nw").grid(row=r, column=0, sticky="nw", padx=(10, 8), pady=3)
        notes = bind_text_editing(
            tk.Text(win, height=4, width=40, bg="#1a1a22", fg=_FG,
                    insertbackground=_FG, wrap="word"))
        if (initial or {}).get("notes"):
            notes.insert("1.0", initial["notes"])
        notes.grid(row=r, column=1, sticky="ew", padx=(0, 10), pady=3)

        result: dict = {}

        def save():
            for f, v in vars_.items():
                val = v.get().strip()
                result[f] = "" if val == self._FREE else val
            result["notes"] = notes.get("1.0", "end").strip()
            win.destroy()

        def skip():
            result.clear()
            win.destroy()

        btns = tk.Frame(win, bg=_BG)
        btns.grid(row=r + 1, column=1, sticky="e", padx=(0, 10), pady=(6, 10))
        tk.Button(btns, text="Save review", command=save, bg="#204020", fg=_FG,
                  activebackground="#2a5a2a").pack(side="left")
        tk.Button(btns, text="Skip", command=skip, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(6, 0))

        win.columnconfigure(1, weight=1)
        win.update_idletasks()
        win.minsize(win.winfo_reqwidth(), win.winfo_reqheight())
        win.grab_set()
        try:
            self.root.wait_window(win)
        finally:
            # A modal grab that outlives its window swallows every click on
            # the main window - the app looks frozen with no error anywhere,
            # which is indistinguishable from the session wedge and was one
            # `wait_window` exception away from happening. Releasing the grab
            # and destroying the window in a `finally` makes the dialog
            # incapable of taking the app with it.
            for release in (win.grab_release, win.destroy):
                try:
                    release()
                except tk.TclError:
                    pass                      # already gone, which is the goal
        return result or None

    @staticmethod
    def _parse_review(path: Path) -> dict:
        """`key : value` lines back into a dict, ignoring the header block."""
        out: dict = {}
        for line in path.read_text().splitlines():
            if ":" not in line:
                continue
            k, _, v = line.partition(":")
            k = k.strip()
            if k and (k in dict(LiveControlApp.REVIEW_FIELDS) or k == "notes"):
                out[k] = v.strip()
        return out

    def _on_edit_review(self) -> None:
        """Re-open a saved review to amend it - gate counts in particular are
        usually only knowable after rewatching the episode."""
        from tkinter import filedialog
        d = filedialog.askdirectory(initialdir=str(EPISODES_ROOT),
                                     title="Pick the episode whose review to edit")
        if not d:
            return
        ep = Path(d)
        existing = {}
        rv = ep / "review.txt"
        if rv.exists():
            try:
                existing = self._parse_review(rv)
            except (OSError, ValueError) as exc:
                # An unreadable review must not stop the dialog opening - the
                # point of Edit review is to FIX a bad one.
                self._log(f"could not read {rv}: {exc}", error=True)
        else:
            self._log(f"{ep.name} has no review yet - creating one")
        answers = self._review_dialog(ep.name, initial=existing)
        if answers is None:
            self._log("edit cancelled")
            return
        self._write_review(ep, answers)

    def _write_review(self, record_dir: Path, answers: dict) -> None:
        """Episode copy + shared log. The log entry for this episode is
        REPLACED, not appended, so editing does not leave two versions of the
        same flight sitting next to each other."""
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        name = Path(record_dir).name
        body = "\n".join(f"{k:<18}: {v}" for k, v in answers.items())
        entry = f"\n## {name}  ({stamp})\n\n```\n{body}\n```\n"
        try:
            Path(record_dir).mkdir(parents=True, exist_ok=True)
            (Path(record_dir) / "review.txt").write_text(f"{name}  {stamp}\n\n{body}\n")
            REVIEW_LOG.parent.mkdir(parents=True, exist_ok=True)
            old = REVIEW_LOG.read_text() if REVIEW_LOG.exists() else ""
            marker = f"\n## {name}  ("
            if marker in old:
                head, _, rest = old.partition(marker)
                _, _, after = rest.partition("```\n")          # end of that block
                _, _, tail = after.partition("```\n")
                REVIEW_LOG.write_text(head + entry.lstrip("\n") + tail)
                self._log(f"review UPDATED -> {name}/review.txt and {REVIEW_LOG}")
            else:
                with REVIEW_LOG.open("a") as f:
                    f.write(entry)
                self._log(f"review saved -> {name}/review.txt and {REVIEW_LOG}")
        except (OSError, ValueError) as exc:
            # ValueError too: `REVIEW_LOG.read_text()` raises UnicodeDecodeError
            # (a ValueError) on a log that picked up a stray byte, and losing
            # the review is bad but losing the app is worse.
            self._log(f"could not save review: {type(exc).__name__}: {exc}",
                      error=True)

    def _finish_session(self) -> None:
        self._session_thread = None
        self._stop_event = None
        connected = self.grabber is not None
        self.start_btn.configure(state="normal" if connected else "disabled")
        self.speed_btn.configure(state="normal" if connected else "disabled")
        self.stop_btn.configure(state="disabled")

    # -- shutdown ----------------------------------------------------------

    def _on_close(self) -> None:
        # Closing must always close. Every step here can fail - a session
        # thread that ignores its stop event, a portal grabber that throws -
        # and the original ran them bare before `root.destroy()`, so any one
        # of them left a window that would not go away.
        self._closing = True                  # stop `_poll` re-arming
        if self._session_thread is not None and self._stop_event is not None:
            self._stop_event.set()
            self._session_thread.join(timeout=5.0)
        try:
            self._save_prefs()
        except Exception:                     # noqa: BLE001 - never block close
            pass
        _close_quietly(self.monitor)
        _close_quietly(self.grabber)
        self.root.destroy()

    def run(self) -> None:
        self.root.deiconify()          # built hidden; see __init__
        self.root.mainloop()
