"""Persistent-grabber recording UI (2026-08-16).

Fixes the actual pain point that had turned into an ever-growing comment
block of hand-typed invocations in scripts/record.py (see
mountnav.recorder.plan's docstring for where that data lives now): the
portal window-picker itself already only needs answering once per machine
(a saved restore token - see capture/portal_grab.py), but every CLI
invocation still re-pays GStreamer pipeline setup and needs the whole
command retyped by hand. This app builds one `Grabber` + one `InputReader`
at "Connect" and reuses them for as many Start/Stop recording sessions as
you like in one sitting - each one only needs course/mount/output path
filled in (or pulled from the plan with one click).

Threading: `Grabber` construction (the portal picker can block for up to
120s waiting on the user) and each recording session both run on their own
background thread, never Tk's main thread - Tk keeps rendering/responding
throughout. Both report back to the main thread through a `queue.Queue`,
drained by a `root.after()` poll - the standard safe pattern for updating
Tk widgets from another thread (direct widget access from a worker thread
is not safe).
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from time import perf_counter
from tkinter import ttk

from mountnav.capture.factory import make_grabber
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.plan import (
    DEFAULT_PLAN_PATH, PlanEntry, load_plan, next_run_out_dir, next_unrecorded_entry,
    normalize_name, recorded_courses, save_plan,
)
from mountnav.recorder.session import addon_version, git_sha, record_episode

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_FAIL = "#ff4040"
_POLL_MS = 100


class RecorderApp:
    def __init__(self) -> None:
        self.grabber = None
        self.input_reader: InputReader | None = None
        self._record_thread: threading.Thread | None = None
        self._stop_event: threading.Event | None = None
        self._connect_thread: threading.Thread | None = None
        self._q: queue.Queue = queue.Queue()  # worker threads -> main thread
        self._t_session_start: float = 0.0
        self._plan_path = DEFAULT_PLAN_PATH
        self._plan_mtime: float | None = None
        self._plan: list[PlanEntry] = []
        self._load_plan_now()

        self.root = tk.Tk()
        self.root.title("MountNav recorder")
        self.root.configure(bg=_BG)
        self.root.geometry("620x520")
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

        form = tk.Frame(self.root, bg=_BG)
        form.pack(fill="x", **pad)
        form.columnconfigure(1, weight=1)

        self.course_var = tk.StringVar()
        self.mount_var = tk.StringVar()
        self.fov_var = tk.StringVar(value="90")
        self.out_var = tk.StringVar(value=str(next_run_out_dir(self._plan)))
        self.seconds_var = tk.StringVar(value="")

        self.course_combo = ttk.Combobox(form, textvariable=self.course_var, width=40)
        self.mount_combo = ttk.Combobox(form, textvariable=self.mount_var, width=40)
        self.course_combo.bind("<FocusOut>", self._on_course_focus_out)
        self.mount_combo.bind("<FocusOut>", self._on_mount_focus_out)
        self._refresh_combobox_values()

        self._row(form, 0, "course", self.course_combo)
        self._row(form, 1, "mount", self.mount_combo)
        self._row(form, 2, "fov", tk.Entry(form, textvariable=self.fov_var, width=10,
                                            bg="#1a1a22", fg=_FG, insertbackground=_FG))
        self._row(form, 3, "out", tk.Entry(form, textvariable=self.out_var,
                                            bg="#1a1a22", fg=_FG, insertbackground=_FG))
        self._row(form, 4, "seconds (blank = until Stop)",
                  tk.Entry(form, textvariable=self.seconds_var, width=10,
                           bg="#1a1a22", fg=_FG, insertbackground=_FG))

        self.fill_btn = tk.Button(form, text="Fill next from plan", command=self._on_fill_plan,
                                   bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.fill_btn.grid(row=5, column=1, sticky="w", pady=(4, 0))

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

        log_frame = tk.Frame(self.root, bg=_BG)
        log_frame.pack(fill="both", expand=True, **pad)
        self.log = tk.Text(log_frame, bg="#1a1a22", fg=_FG, font=("monospace", 9),
                            state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True)

    def _row(self, parent, row: int, label: str, widget) -> None:
        tk.Label(parent, text=label, font=("monospace", 10), fg=_FG_DIM, bg=_BG).grid(
            row=row, column=0, sticky="w", pady=2
        )
        widget.grid(row=row, column=1, sticky="ew", pady=2, padx=(8, 0))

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
                input_reader = InputReader()
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("connect_error", str(exc)))
                return
            self._q.put(("connected", (grabber, input_reader, backend)))

        self._connect_thread = threading.Thread(target=worker, daemon=True)
        self._connect_thread.start()

    def _on_disconnect(self) -> None:
        if self._record_thread is not None:
            self._log("stop the current recording before disconnecting", error=True)
            return
        if self.input_reader is not None:
            self.input_reader.close()
        if self.grabber is not None:
            self.grabber.close()
        self.grabber = None
        self.input_reader = None
        self.connect_btn.configure(state="normal")
        self.disconnect_btn.configure(state="disabled")
        self.start_btn.configure(state="disabled")
        self.conn_status.configure(text="not connected", fg=_FG_DIM)
        self._log("disconnected")

    # -- plan --------------------------------------------------------------
    # `data/course_plan.json` isn't only-ours: the user edits it directly
    # too (this file's docstring), so it's reloaded from disk whenever it
    # might have changed rather than trusted from a one-time load - an
    # mtime check keeps that cheap even though `_poll()` calls it 10x/sec.

    def _load_plan_now(self) -> None:
        self._plan = load_plan(self._plan_path)
        try:
            self._plan_mtime = self._plan_path.stat().st_mtime
        except FileNotFoundError:
            self._plan_mtime = None

    def _refresh_plan_if_changed(self) -> None:
        try:
            mtime = self._plan_path.stat().st_mtime
        except FileNotFoundError:
            mtime = None
        if mtime == self._plan_mtime:
            return
        self._load_plan_now()
        self._refresh_combobox_values()

    def _refresh_combobox_values(self) -> None:
        self.course_combo["values"] = sorted({e.course for e in self._plan})
        self.mount_combo["values"] = sorted({e.mount for e in self._plan})

    def _on_course_focus_out(self, _event=None) -> None:
        self.course_var.set(normalize_name(self.course_var.get()))

    def _on_mount_focus_out(self, _event=None) -> None:
        self.mount_var.set(normalize_name(self.mount_var.get()))

    def _on_fill_plan(self) -> None:
        self._refresh_plan_if_changed()
        entry = next_unrecorded_entry(self._plan, recorded_courses())
        if entry is None:
            self._log("every planned course already has a recording")
            return
        self.course_var.set(entry.course)
        self.mount_var.set(entry.mount)
        self.out_var.set(str(next_run_out_dir(self._plan)))
        self._log(f"filled from plan: {entry.course} / {entry.mount} ({entry.section})")

    def _add_to_plan_if_new(self, course: str, mount: str, run_hint: str) -> None:
        """Any course/mount pair typed straight into the form (not pulled
        from "Fill next from plan") that isn't already in the plan gets
        appended to it, tagged section="manual" so it's distinguishable
        from the curated main/dirty/control entries - the plan should
        reflect everything that's actually been flown, not just what was
        pre-planned, per the user's 2026-08-17 request."""
        self._refresh_plan_if_changed()  # don't clobber a concurrent hand-edit
        if any(e.course == course and e.mount == mount for e in self._plan):
            return
        new_entry = PlanEntry(course=course, mount=mount, run_hint=run_hint, section="manual")
        self._plan = [*self._plan, new_entry]
        save_plan(self._plan, self._plan_path)
        self._plan_mtime = self._plan_path.stat().st_mtime
        self._refresh_combobox_values()
        self._log(f"added to plan: {course} / {mount} ({run_hint})")

    # -- record / stop -----------------------------------------------------

    def _on_start(self) -> None:
        course = normalize_name(self.course_var.get())
        mount = normalize_name(self.mount_var.get())
        self.course_var.set(course)
        self.mount_var.set(mount)
        out = self.out_var.get().strip()
        if not course or not mount or not out:
            self._log("course, mount, and out are all required", error=True)
            return
        try:
            fov = float(self.fov_var.get())
        except ValueError:
            self._log("fov must be a number", error=True)
            return
        seconds_str = self.seconds_var.get().strip()
        deadline = None
        if seconds_str:
            try:
                deadline = perf_counter() + float(seconds_str)
            except ValueError:
                self._log("seconds must be a number, or blank", error=True)
                return

        out_dir = Path(out)
        self._add_to_plan_if_new(course, mount, out_dir.name)
        manifest_extra = {
            "course": course, "mount": mount, "fov": fov,
            "addon_version": addon_version(), "git_sha": git_sha(),
            "backend": self.backend_var.get(),
        }

        self._stop_event = threading.Event()
        self._t_session_start = perf_counter()
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.fill_btn.configure(state="disabled")
        self.session_status.configure(text=f"recording -> {out_dir}", fg=_ACCENT)
        self._log(f"recording -> {out_dir} (course={course}, mount={mount})")

        stop_event = self._stop_event

        def on_tick(n_written: int, elapsed_s: float) -> None:
            self._q.put(("tick", (n_written, elapsed_s)))

        def worker() -> None:
            try:
                manifest = record_episode(
                    self.grabber, self.input_reader, out_dir, manifest_extra,
                    deadline=deadline, stop_event=stop_event, on_tick=on_tick,
                )
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                self._q.put(("record_error", str(exc)))
                return
            self._q.put(("record_done", manifest))

        self._record_thread = threading.Thread(target=worker, daemon=True)
        self._record_thread.start()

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
        self._refresh_plan_if_changed()
        self.root.after(_POLL_MS, self._poll)

    def _handle(self, kind: str, payload) -> None:
        if kind == "connected":
            self.grabber, self.input_reader, backend = payload
            self.conn_status.configure(text=f"connected ({backend})", fg=_ACCENT)
            self.connect_btn.configure(state="disabled")
            self.disconnect_btn.configure(state="normal")
            self.start_btn.configure(state="normal")
            self._log(f"connected ({backend})")
        elif kind == "connect_error":
            self.conn_status.configure(text="not connected", fg=_FAIL)
            self.connect_btn.configure(state="normal")
            self._log(f"connect failed: {payload}", error=True)
        elif kind == "tick":
            n_written, elapsed_s = payload
            fps = n_written / elapsed_s if elapsed_s > 0 else 0.0
            self.session_status.configure(
                text=f"recording: {n_written} frames, {elapsed_s:.0f}s, {fps:.1f} fps", fg=_ACCENT
            )
        elif kind == "record_error":
            self.session_status.configure(text="idle", fg=_FG_DIM)
            self._log(f"recording failed: {payload}", error=True)
            self._finish_session()
        elif kind == "record_done":
            manifest = payload
            dt = perf_counter() - self._t_session_start
            self._log(f"wrote {manifest['n_frames']} ticks over {dt:.1f}s "
                       f"({manifest['n_frames'] / max(dt, 1e-9):.1f} fps sustained)")
            self._log(f"decode failures: {manifest['decode_failures']}  "
                       f"dropped fraction: {manifest['dropped_tick_fraction']:.2%}")
            self.session_status.configure(text="idle", fg=_FG_DIM)
            self.out_var.set(str(next_run_out_dir(self._plan)))
            self._finish_session()

    def _finish_session(self) -> None:
        self._record_thread = None
        self._stop_event = None
        self.start_btn.configure(state="normal" if self.grabber is not None else "disabled")
        self.stop_btn.configure(state="disabled")
        self.fill_btn.configure(state="normal")

    # -- shutdown ----------------------------------------------------------

    def _on_close(self) -> None:
        if self._record_thread is not None and self._stop_event is not None:
            self._stop_event.set()
            self._record_thread.join(timeout=5.0)
        if self.input_reader is not None:
            self.input_reader.close()
        if self.grabber is not None:
            self.grabber.close()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()
