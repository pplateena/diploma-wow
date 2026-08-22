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
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from evdev import ecodes

from mountnav.actuation.live_input import LiveInputMonitor
from mountnav.actuation.live_session import run_live_control
from mountnav.actuation.logging import LoggingActuator
from mountnav.actuation.uinput_actuator import COUNTS_PER_DEGREE, UInputActuator
from mountnav.capture.factory import make_grabber
from mountnav.perception.fallback import FallbackDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.recorder.session import addon_version, git_sha
from mountnav.tracking.tracker import Tracker
from mountnav.viewer.detector_config import DetectorConfigPanel, build_detector

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_FAIL = "#ff4040"
_TOGGLE_KEY_CODE = ecodes.KEY_F3  # matches live_control.py's own default, not exposed here
_POLL_MS = 100


class LiveControlApp:
    def __init__(self) -> None:
        self.grabber = None
        self.monitor: LiveInputMonitor | None = None
        self._connect_thread: threading.Thread | None = None
        self._session_thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._q: queue.Queue = queue.Queue()

        self.root = tk.Tk()
        self.root.title("MountNav live control")
        self.root.configure(bg=_BG)
        self.root.geometry("640x760")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_widgets()
        self._poll()

    # -- layout ---------------------------------------------------------

    def _build_widgets(self) -> None:
        pad = {"padx": 8, "pady": 4}

        conn = tk.Frame(self.root, bg=_BG)
        conn.pack(fill="x", **pad)
        tk.Label(conn, text="backend", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(
            side="left"
        )
        self.backend_var = tk.StringVar(value="portal")
        ttk.Combobox(conn, textvariable=self.backend_var, values=["portal", "mss"],
                     state="readonly", width=8).pack(side="left", padx=(4, 12))
        self.connect_btn = tk.Button(conn, text="Connect", command=self._on_connect,
                                      bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.connect_btn.pack(side="left")
        self.disconnect_btn = tk.Button(conn, text="Disconnect", command=self._on_disconnect,
                                         bg="#2a2a34", fg=_FG, activebackground="#3a3a48",
                                         state="disabled")
        self.disconnect_btn.pack(side="left", padx=(4, 0))
        self.conn_status = tk.Label(conn, text="not connected", font=("monospace", 10),
                                     fg=_FG_DIM, bg=_BG)
        self.conn_status.pack(side="left", padx=12)

        tk.Label(self.root, text="detector", font=("monospace", 10, "bold"), fg=_FG, bg=_BG,
                 anchor="w").pack(fill="x", padx=8, pady=(8, 0))
        self.detector_panel = DetectorConfigPanel(self.root)
        self.detector_panel.frame.pack(fill="x", padx=8, pady=(0, 4))

        tk.Label(self.root, text="fallback detector (optional - tried only when the primary "
                                  "finds nothing; leave 'none')", font=("monospace", 9), fg=_FG_DIM,
                 bg=_BG, anchor="w").pack(fill="x", padx=8, pady=(4, 0))
        self.fallback_panel = DetectorConfigPanel(self.root)
        self.fallback_panel.frame.pack(fill="x", padx=8, pady=(0, 4))

        form = tk.Frame(self.root, bg=_BG)
        form.pack(fill="x", **pad)
        form.columnconfigure(1, weight=1)

        self.k_p_var = tk.StringVar(value="200.0")
        self.k_lead_var = tk.StringVar(value="3.0")
        self.pitch_sign_var = tk.StringVar(value="1.0")
        self.record_dir_var = tk.StringVar(value="")
        self.dry_run_var = tk.BooleanVar(value=False)
        self.fresh_only_var = tk.BooleanVar(value=True)

        self._row(form, 0, "k_p", tk.Entry(form, textvariable=self.k_p_var, width=10,
                                            bg="#1a1a22", fg=_FG, insertbackground=_FG))
        self._row(form, 1, "k_lead", tk.Entry(form, textvariable=self.k_lead_var, width=10,
                                               bg="#1a1a22", fg=_FG, insertbackground=_FG))
        pitch_combo = ttk.Combobox(form, textvariable=self.pitch_sign_var,
                                    values=["1.0", "-1.0"], state="readonly", width=8)
        self._row(form, 2, "pitch sign", pitch_combo)
        self._row(form, 3, "record dir (auto-suggested; blank = don't record)",
                  tk.Entry(form, textvariable=self.record_dir_var,
                           bg="#1a1a22", fg=_FG, insertbackground=_FG))
        tk.Checkbutton(form, text="dry run (no real mouse injection)", variable=self.dry_run_var,
                       fg=_FG, bg=_BG, selectcolor="#1a1a22", activebackground=_BG,
                       activeforeground=_FG).grid(row=4, column=1, sticky="w", pady=(4, 0))
        tk.Checkbutton(form, text="steer only on fresh detection (no coasting on stale/"
                                   "extrapolated targets - see docs/devlog.md 2026-08-21)",
                       variable=self.fresh_only_var, fg=_FG, bg=_BG, selectcolor="#1a1a22",
                       activebackground=_BG, activeforeground=_FG).grid(
            row=5, column=1, sticky="w", pady=(4, 0))

        controls = tk.Frame(self.root, bg=_BG)
        controls.pack(fill="x", **pad)
        self.start_btn = tk.Button(controls, text="Start", command=self._on_start,
                                    bg="#204020", fg=_FG, activebackground="#2a5a2a",
                                    state="disabled")
        self.start_btn.pack(side="left")
        self.stop_btn = tk.Button(controls, text="Stop", command=self._on_stop,
                                   bg="#402020", fg=_FG, activebackground="#5a2a2a",
                                   state="disabled")
        self.stop_btn.pack(side="left", padx=(4, 0))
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
        for var in (self.detector_panel.kind_var, self.detector_panel.head_path_var,
                    self.detector_panel.yolo_weights_var, self.fallback_panel.kind_var,
                    self.fallback_panel.head_path_var, self.fallback_panel.yolo_weights_var):
            var.trace_add("write", lambda *_args: self._suggest_record_dir())

    def _row(self, parent, row: int, label: str, widget) -> None:
        tk.Label(parent, text=label, font=("monospace", 10), fg=_FG_DIM, bg=_BG).grid(
            row=row, column=0, sticky="w", pady=2
        )
        widget.grid(row=row, column=1, sticky="ew", pady=2, padx=(8, 0))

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

    def _suggest_record_dir(self) -> None:
        primary = self._weights_stem(self.detector_panel)
        if primary is None:
            return
        fallback = self._weights_stem(self.fallback_panel)
        base = "_".join(["live", primary, *([fallback] if fallback else [])])
        n = 1
        while (Path("data/episodes") / f"{base}_{n}").exists():
            n += 1
        suggestion = f"data/episodes/{base}_{n}"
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
            try:
                grabber = make_grabber(backend, None)
                monitor = LiveInputMonitor(toggle_key_code=_TOGGLE_KEY_CODE, start_armed=False)
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("connect_error", str(exc)))
                return
            self._q.put(("connected", (grabber, monitor, backend)))

        self._connect_thread = threading.Thread(target=worker, daemon=True)
        self._connect_thread.start()

    def _on_disconnect(self) -> None:
        if self._session_thread is not None:
            self._log("stop the current session before disconnecting", error=True)
            return
        if self.monitor is not None:
            self.monitor.close()
        if self.grabber is not None:
            self.grabber.close()
        self.grabber = None
        self.monitor = None
        self.connect_btn.configure(state="normal")
        self.disconnect_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled")
        self.conn_status.configure(text="not connected", fg=_FG_DIM)
        self._log("disconnected")

    # -- start / stop --------------------------------------------------------

    def _on_start(self) -> None:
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
        record_dir = Path(record_dir_str) if record_dir_str else None
        if record_dir is not None and record_dir.exists() and any(record_dir.iterdir()):
            self._log(f"{record_dir} already exists and is not empty - refusing to overwrite",
                      error=True)
            return

        has_fallback = fallback_config["kind"] != "none"
        manifest_extra = {
            "kind": "live_control", "detector": config["kind"],
            "weights": str(config.get("head_path") or config.get("weights_path")),
            "fallback_detector": fallback_config["kind"] if has_fallback else None,
            "fallback_weights": str(fallback_config.get("head_path")
                                     or fallback_config.get("weights_path")) if has_fallback else None,
            "k_p": k_p, "k_lead": k_lead, "steer_on_fresh_detection_only": fresh_only,
            "backend": self.backend_var.get(), "dry_run": dry_run,
            "addon_version": addon_version(), "git_sha": git_sha(),
            **{k: v for k, v in config.items() if k not in ("kind", "head_path", "weights_path")},
        }

        self.start_btn.configure(state="disabled")
        self.session_status.configure(text="loading detector ...", fg=_FG_DIM)
        fallback_str = f" -> fallback={manifest_extra['fallback_detector']}" if has_fallback else ""
        self._log(f"starting -> detector={config['kind']} weights={manifest_extra['weights']}"
                   f"{fallback_str}")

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
            actuator = LoggingActuator() if dry_run else UInputActuator(COUNTS_PER_DEGREE)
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

        self._session_thread = threading.Thread(target=worker, daemon=True)
        self._session_thread.start()

    def _on_stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        self.stop_btn.configure(state="disabled")
        self.session_status.configure(text="stopping ...", fg=_FG_DIM)

    # -- main-thread poll loop --------------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                kind, payload = self._q.get_nowait()
                self._handle(kind, payload)
        except queue.Empty:
            pass
        self.root.after(_POLL_MS, self._poll)

    def _handle(self, kind: str, payload) -> None:
        if kind == "connected":
            self.grabber, self.monitor, backend = payload
            self.conn_status.configure(text=f"connected ({backend})", fg=_ACCENT)
            self.connect_btn.configure(state="disabled")
            self.disconnect_btn.configure(state="normal")
            self.start_btn.configure(state="normal")
            self._log(f"connected ({backend})")
        elif kind == "connect_error":
            self.conn_status.configure(text="not connected", fg=_FAIL)
            self.connect_btn.configure(state="normal")
            self._log(f"connect failed: {payload}", error=True)
        elif kind == "detector_error":
            self._log(f"detector failed to load: {payload}", error=True)
            self.session_status.configure(text="idle", fg=_FG_DIM)
            self._finish_session()
        elif kind == "started":
            self.stop_btn.configure(state="normal")
            self.session_status.configure(text="running - press F3 in-game to arm", fg=_ACCENT)
        elif kind == "log":
            self._log(str(payload))
        elif kind == "status":
            s = payload
            injected_str = f"  injected={s['injected']}" if s["injected"] is not None else ""
            self.status_label.configure(
                text=f"{s['hz']:.1f}Hz  armed={s['armed']}  state={s['state']}  "
                     f"dyaw={s['dyaw']:.1f}  dpitch={s['dpitch']:.1f}{injected_str}"
            )
        elif kind == "session_done":
            self.session_status.configure(text="idle", fg=_FG_DIM)
            self.status_label.configure(text="")
            self._finish_session()

    def _finish_session(self) -> None:
        self._session_thread = None
        self._stop_event = None
        self.start_btn.configure(state="normal" if self.grabber is not None else "disabled")
        self.stop_btn.configure(state="disabled")

    # -- shutdown ----------------------------------------------------------

    def _on_close(self) -> None:
        if self._session_thread is not None and self._stop_event is not None:
            self._stop_event.set()
            self._session_thread.join(timeout=5.0)
        if self.monitor is not None:
            self.monitor.close()
        if self.grabber is not None:
            self.grabber.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
