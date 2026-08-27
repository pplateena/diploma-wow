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
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from tkinter import ttk

from mountnav.actuation.speed_control import SpeedController
from mountnav.actuation.uinput_actuator import COUNTS_PER_DEGREE, UInputActuator
from mountnav.capture.factory import make_grabber
from mountnav.recorder.input_capture import InputReader
from mountnav.recorder.plan import (
    DEFAULT_EPISODES_ROOT, DEFAULT_PLAN_PATH, SECTIONS, PlanEntry, distinct_values,
    load_plan, next_run_out_dir,
    normalize_name, recorded_runs, save_plan, unrecorded_entries,
)
from mountnav.recorder.session import addon_version, git_sha, record_episode

#: The three form fields that, together with `out`, ARE the run's identity.
#: `section` is the one that cannot be recovered from a finished recording, and
#: the one the gen5 training guard admits or refuses on - but a wrong `course`
#: or `mount` in a manifest is just as unrecoverable a lie about what was flown.
IDENTITY_FIELDS = ("course", "mount", "section")


@dataclass(frozen=True)
class PlanReconciliation:
    """Verdict on "does the form agree with the plan row for `out`?".

    `ok=False` means do not record. `moved=True` means `out_dir` is NOT the
    directory that was passed in - the entered fields identified a different
    planned run and `out` followed them there."""
    ok: bool
    out_dir: Path
    moved: bool
    messages: tuple[str, ...] = ()


def reconcile_form_with_plan(
    plan: list[PlanEntry],
    course: str,
    mount: str,
    section: str,
    out_dir: Path,
    recorded: frozenset[str] | set[str] = frozenset(),
) -> PlanReconciliation:
    """Make the typed fields win over whatever "Fill next from plan" left behind.

    The incident this exists for (2026-08-27): the operator filled the form
    from the plan (`g5_wild_opt2`, clean-optimal/sandstone_drake), then changed
    `section` and `mount` to fly `g5_wild_bad1` instead - and did not change
    `out`. 22 GiB landed in `data/episodes/g5_wild_opt2` with a manifest saying
    `clean-bad`, the directory name and the run's identity disagreeing, and
    nothing said a word. The form is the source of truth; `out` is the thing
    that has to catch up, or the recording has to not happen.

    Three outcomes, and never a guess:
      * the plan has no row for `out`'s basename, or it agrees -> record.
      * the fields uniquely identify exactly one OTHER planned run that has no
        episode directory yet -> re-point `out` at it and say so.
      * anything else (no match, several matches, or the match is already
        recorded and re-pointing would write into it) -> refuse, naming every
        field that disagrees and what each side holds.
    """
    row = next((e for e in plan if e.run_hint == out_dir.name), None)
    if row is None:
        # Nothing planned under this name: a hand-typed run, whose identity is
        # by definition whatever was entered. `_add_to_plan_if_new` appends it.
        return PlanReconciliation(True, out_dir, False)

    form = {"course": course, "mount": mount, "section": section}
    # An empty field is not an assertion, so it cannot disagree with anything;
    # `course`/`mount` are required earlier in `_on_start` regardless.
    disagreements = [(f, form[f], getattr(row, f))
                     for f in IDENTITY_FIELDS
                     if form[f] and form[f] != getattr(row, f)]
    if not disagreements:
        return PlanReconciliation(True, out_dir, False)

    detail = tuple(
        f"  {f}: form says {fv!r}, plan row {row.run_hint!r} says {pv!r}"
        for f, fv, pv in disagreements
    )
    matches = [e for e in plan
               if e.run_hint != row.run_hint
               and all(getattr(e, f) == form[f] for f in IDENTITY_FIELDS)]

    if len(matches) == 1 and matches[0].run_hint not in recorded:
        target = matches[0]
        return PlanReconciliation(
            True, out_dir.parent / target.run_hint, True,
            (f"out moved: {out_dir.name} -> {target.run_hint} - the entered "
             f"fields identify that planned run, not this one",
             *detail),
        )

    if not matches:
        why = ("no planned run matches the entered fields - fix them, fix "
               "`out`, or add the row to the plan by hand")
    elif len(matches) > 1:
        names = ", ".join(sorted(e.run_hint for e in matches))
        why = (f"{len(matches)} planned runs match the entered fields "
               f"({names}) - set `out` to the one you mean")
    else:
        why = (f"{matches[0].run_hint} matches the entered fields but already "
               f"has an episode directory - `out` was not moved into it")
    return PlanReconciliation(
        False, out_dir, False,
        (f"REFUSED: the form disagrees with the plan row for {out_dir.name!r}; "
         f"nothing was recorded",
         *detail, "  " + why),
    )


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
        self._episodes_root = DEFAULT_EPISODES_ROOT
        self._plan_mtime: float | None = None
        self._plan: list[PlanEntry] = []
        #: `run_hint` last offered by "Fill next from plan" - see `_on_fill_plan`.
        self._fill_cursor: str | None = None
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
        # `section` reaches the plan (and through it every --sections
        # training selection), so it is an editable field rather than the
        # hardcoded "manual" a hand-typed run used to get. It is also the ONLY
        # chance to set it: nothing about a finished episode says whether the
        # pilot was flying the line or deliberately making mistakes to recover
        # from, so an untagged run cannot be sorted into a pool afterwards.
        self.section_var = tk.StringVar(value=SECTIONS[0])
        self.out_var = tk.StringVar(value=str(next_run_out_dir(self._plan)))
        self.seconds_var = tk.StringVar(value="")

        self.course_combo = ttk.Combobox(form, textvariable=self.course_var, width=40)
        self.mount_combo = ttk.Combobox(form, textvariable=self.mount_var, width=40)
        self.course_combo.bind("<FocusOut>", self._on_course_focus_out)
        self.mount_combo.bind("<FocusOut>", self._on_mount_focus_out)

        # Canonical pools first, then anything already in the plan - the same
        # pick-or-type rule the timeline screen's plan editor uses, so a
        # section is chosen rather than respelled, and a hand-set value from an
        # older run is still offered instead of being quietly unavailable.
        self.section_combo = ttk.Combobox(form, textvariable=self.section_var, width=16)
        self._refresh_combobox_values()

        self._row(form, 0, "course", self.course_combo)
        self._row(form, 1, "mount", self.mount_combo)
        self._row(form, 2, "section", self.section_combo)
        self._row(form, 3, "fov", tk.Entry(form, textvariable=self.fov_var, width=10,
                                            bg="#1a1a22", fg=_FG, insertbackground=_FG))
        self._row(form, 4, "out", tk.Entry(form, textvariable=self.out_var,
                                            bg="#1a1a22", fg=_FG, insertbackground=_FG))
        self._row(form, 5, "seconds (blank = until Stop)",
                  tk.Entry(form, textvariable=self.seconds_var, width=10,
                           bg="#1a1a22", fg=_FG, insertbackground=_FG))

        # Both ON by default, and that is the point of them (2026-08-27): a run
        # recorded without the speed rule demonstrates a mount the live system
        # no longer flies, and a run recorded without the in_race gate needs its
        # menu/queue preamble trimmed by hand afterwards.
        self.speed_rule_var = tk.BooleanVar(value=True)
        self.in_race_var = tk.BooleanVar(value=True)
        toggles = tk.Frame(form, bg=_BG)
        toggles.grid(row=6, column=1, sticky="w", pady=(4, 0))
        tk.Checkbutton(toggles, text="speed rule", variable=self.speed_rule_var,
                       bg=_BG, fg=_FG, selectcolor="#1a1a22", activebackground=_BG,
                       activeforeground=_FG, font=("monospace", 10)).pack(side="left")
        tk.Checkbutton(toggles, text="start/stop on in_race", variable=self.in_race_var,
                       bg=_BG, fg=_FG, selectcolor="#1a1a22", activebackground=_BG,
                       activeforeground=_FG, font=("monospace", 10)).pack(side="left",
                                                                          padx=(8, 0))

        self.fill_btn = tk.Button(form, text="Fill next from plan", command=self._on_fill_plan,
                                   bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self.fill_btn.grid(row=7, column=1, sticky="w", pady=(4, 0))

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
        self.section_combo["values"] = list(SECTIONS) + [
            s for s in distinct_values(self._plan, "section") if s not in SECTIONS]

    def _on_course_focus_out(self, _event=None) -> None:
        self.course_var.set(normalize_name(self.course_var.get()))

    def _on_mount_focus_out(self, _event=None) -> None:
        self.mount_var.set(normalize_name(self.mount_var.get()))

    def _on_fill_plan(self) -> None:
        """Offer a planned run that has no episode directory yet, CYCLING
        through them in plan order, one per press, wrapping at the end.

        Keyed on `run_hint`, not course (2026-08-24): a plan listing several
        laps of one course is several units of work, and the course-keyed
        test retired after the first of them. `out` becomes that entry's own
        run directory rather than a fresh number, so filling from the plan
        records into the run the plan actually asked for.

        Cycling (2026-08-27) fixes the button that only ever offered one row:
        filling a form creates no directory, so "first unrecorded entry" was
        the same answer forever, and the only way to reach any other planned
        run was to hand-edit the fields - which is exactly how a 22 GiB flight
        got recorded under the wrong identity (see `reconcile_form_with_plan`).

        The cursor is the `run_hint` last offered, NOT an index, and the
        pending list is recomputed from disk on every press. That makes every
        reset fall out for free instead of needing to be detected: a hint that
        is no longer pending - because that run got recorded, or the plan was
        edited or shrank underneath us - simply isn't found, and the cycle
        restarts at the first outstanding run. An index would need bounds
        checks against a list that changes shape between presses."""
        self._refresh_plan_if_changed()
        pending = unrecorded_entries(self._plan, recorded_runs(self._episodes_root))
        if not pending:
            self._fill_cursor = None
            self._log("every planned run already has a recording")
            return
        hints = [e.run_hint for e in pending]
        # Not found (first press, or the set changed under the cursor) -> 0.
        # A single pending entry is `(0 + 1) % 1 == 0`: it keeps being offered,
        # which is correct, not a stuck button.
        idx = (hints.index(self._fill_cursor) + 1) % len(pending) \
            if self._fill_cursor in hints else 0
        entry = pending[idx]
        self._fill_cursor = entry.run_hint
        self.course_var.set(entry.course)
        self.mount_var.set(entry.mount)
        self.section_var.set(entry.section)
        self.out_var.set(str(self._episodes_root / entry.run_hint))
        # Name the plan file, not just the row. `section` is what the gen5
        # training guard admits or refuses on, so "which plan said that" is
        # the provenance of the decision — and the recorder and the trainer
        # now read the same file, which is worth being able to confirm from
        # the log rather than from memory. The (n/total) says where in the
        # cycle this press landed, so repeated presses read as progress
        # rather than as a button that does nothing.
        self._log(f"filled from plan ({idx + 1}/{len(pending)}): {self._plan_path}")
        self._log(f"  {entry.course} / {entry.mount} "
                  f"({entry.section}) -> {entry.run_hint}")

    def _add_to_plan_if_new(self, course: str, mount: str, run_hint: str,
                            section: str = "manual") -> bool:
        """Any course/mount pair typed straight into the form (not pulled
        from "Fill next from plan") that isn't already in the plan gets
        appended to it, tagged section="manual" so it's distinguishable
        from the curated main/dirty/control entries - the plan should
        reflect everything that's actually been flown, not just what was
        pre-planned, per the user's 2026-08-17 request.

        Returns False if the caller must NOT record.

        It briefly did the opposite (overwrite an existing row's `section`
        with the form's, on the reasoning that section is unrecoverable so the
        form should win), and that is what corrupted the plan on 2026-08-27:
        the operator changed section+mount to fly `g5_wild_bad1` while `out`
        still pointed at `g5_wild_opt2`, so the plan was rewritten to say
        `g5_wild_opt2` was a `clean-bad` run - describing a flight that was
        never made under that name, and destroying the only record of what the
        row had meant. The form winning is right; the form winning HERE is not,
        because by this point the frames are about to be written and the plan
        edit would be the only trace of the disagreement. A row that disagrees
        with the form is the bug signal itself, so it is refused, never
        overwritten - `reconcile_form_with_plan` has already offered to move
        `out` to the row the fields actually name, which is the fix that keeps
        both the plan and the recording honest. Only genuinely new rows are
        appended."""
        self._refresh_plan_if_changed()  # don't clobber a concurrent hand-edit
        # keyed on the run, matching "fill next from plan": several laps of
        # one course are several entries, not one
        existing = next((e for e in self._plan if e.run_hint == run_hint), None)
        if existing is not None:
            form = {"course": course, "mount": mount, "section": section}
            clashes = [(f, form[f], getattr(existing, f)) for f in IDENTITY_FIELDS
                       if form[f] and form[f] != getattr(existing, f)]
            if clashes:
                self._log(f"REFUSED: plan row {run_hint!r} disagrees with the "
                          f"form; the plan was NOT rewritten and nothing was "
                          f"recorded", error=True)
                for f, fv, pv in clashes:
                    self._log(f"  {f}: form says {fv!r}, plan says {pv!r}",
                              error=True)
                return False
            return True
        new_entry = PlanEntry(course=course, mount=mount, run_hint=run_hint,
                              section=section or "manual")
        self._plan = [*self._plan, new_entry]
        save_plan(self._plan, self._plan_path)
        self._plan_mtime = self._plan_path.stat().st_mtime
        self._refresh_combobox_values()
        self._log(f"added to plan: {course} / {mount} ({run_hint})")
        return True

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
        section = normalize_name(self.section_var.get())
        self.section_var.set(section)

        # The entered fields decide, not whatever "Fill next from plan" left in
        # `out`. Either they agree with the plan row for `out`, or they name a
        # different planned run and `out` moves to it, or we do not record at
        # all - a manifest that disagrees with its own directory name is not
        # something the operator finds out about until training refuses the run.
        self._refresh_plan_if_changed()
        verdict = reconcile_form_with_plan(
            self._plan, course, mount, section, out_dir,
            recorded=recorded_runs(out_dir.parent),
        )
        for msg in verdict.messages:
            self._log(msg, error=not verdict.ok)
        if not verdict.ok:
            return
        if verdict.moved:
            out_dir = verdict.out_dir
            self.out_var.set(str(out_dir))

        if not self._add_to_plan_if_new(course, mount, out_dir.name, section):
            return
        manifest_extra = {
            "course": course, "mount": mount, "fov": fov,
            # so an episode says which section it belongs to without a
            # course_plan.json lookup by run_hint
            "section": section,
            "addon_version": addon_version(), "git_sha": git_sha(),
            "backend": self.backend_var.get(),
        }

        self._stop_event = threading.Event()
        self._t_session_start = perf_counter()
        speed_rule = bool(self.speed_rule_var.get())
        in_race_gate = bool(self.in_race_var.get())
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.fill_btn.configure(state="disabled")
        self.session_status.configure(
            text="waiting for in_race ..." if in_race_gate else f"recording -> {out_dir}",
            fg=_ACCENT)
        # `section` is in the line because it is the one field that cannot be
        # recovered after the flight - it must be wrong VISIBLY, not silently.
        self._log(f"recording -> {out_dir} (course={course}, mount={mount}, "
                  f"section={manifest_extra['section']}, speed_rule={speed_rule}, "
                  f"in_race_gate={in_race_gate})")
        if in_race_gate:
            self._log("waiting for the in_race edge - start the race when ready")

        stop_event = self._stop_event

        def on_tick(n_written: int, elapsed_s: float) -> None:
            self._q.put(("tick", (n_written, elapsed_s)))

        def worker() -> None:
            actuator = None
            controller = None
            if speed_rule:
                try:
                    # `abilities=True` (the default) is what makes the key
                    # device exist at all - a steering-only actuator raises on
                    # a real press by design.
                    actuator = UInputActuator(COUNTS_PER_DEGREE, abilities=True)
                    controller = SpeedController()
                except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
                    # Record anyway, but WITHOUT the rule: an episode whose
                    # manifest claims `speed_rule: true` while nothing was ever
                    # injected is a lie in the training set, and losing the run
                    # entirely is worse than losing the rule.
                    actuator, controller = None, None
                    self._q.put(("log_error",
                                 f"speed rule OFF - could not open the key device: "
                                 f"{type(exc).__name__}: {exc}"))
            try:
                manifest = record_episode(
                    self.grabber, self.input_reader, out_dir, manifest_extra,
                    deadline=deadline, stop_event=stop_event, on_tick=on_tick,
                    speed_controller=controller, actuator=actuator,
                    in_race_gate=in_race_gate,
                    on_wait=lambda elapsed: self._q.put(("wait", elapsed)),
                    on_log=lambda msg: self._q.put(("log", msg)),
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
        elif kind == "log":
            self._log(payload)
        elif kind == "log_error":
            self._log(payload, error=True)
        elif kind == "wait":
            self.session_status.configure(
                text=f"waiting for in_race ... {payload:.0f}s", fg=_FG_DIM)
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
