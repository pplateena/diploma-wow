"""The frame-selection screen: criterion, model and scope as a form
(2026-08-26).

This is the UI over `viewer/targeting.py` (which frames), `viewer/variants.py`
(from which detector), `viewer/courses.py` (over which part of the world) and
`viewer/cache_runner.py` (fill the cache first). Everything the three rounds
of criterion-churn had to edit a script's CLI defaults for is a widget here,
and the whole form round-trips through `TargetSpec` into `label_view_prefs
.json`, so the next criterion is a number someone types rather than a commit.

## Three axes, one scope control

The scope chosen at the top drives BOTH halves of the screen: the same
episode list that a plan is drawn from is the one a cache run observes. They
were separate before (a hand-run `run.py` with one episode list, a
`label_targets.py` with another) and drifting between them is how a batch
comes back mostly empty for reasons that look like a bad criterion.

Scope resolves to an **explicit episode list** stored in the spec rather than
to a rule re-evaluated later, so a saved spec reproduces the same batch after
new episodes are recorded.

## Nothing here constructs a detector

The whole screen reads JSON: cached detections, `ticks.jsonl`, `meta.json`.
The GPU only ever runs inside the cache panel's subprocess, only on an
explicit press, and it can be killed. That is what makes the screen usable
during a training run or a live flight, which is when it is actually wanted.

## Long work runs off the UI thread

Planning parses one detections file per episode (95 of them) and course
grouping reads 95 `ticks.jsonl`. Both are worker threads posting into a
`queue.Queue` that a `after()` poll drains - not `after()` called from the
worker, which is only accidentally safe.
"""
from __future__ import annotations

import json
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from typing import Callable

from mountnav.stages import default_model, default_stage
from mountnav.viewer.cache_runner import build_job
from mountnav.viewer.courses import Course, centroids, group_courses, label_coverage
from mountnav.viewer.episodes import DEFAULT_EPISODES_ROOT, default_labels_path
from mountnav.viewer.frame_list import FrameList, parse_frame_list
from mountnav.viewer.labels_io import load_labels
from mountnav.viewer.prefs import load_prefs, save_prefs
from mountnav.viewer.suggestions import DEFAULT_VARIANT
from mountnav.viewer.targeting import GROUPS, TargetSpec, criteria, group_of, plan
from mountnav.viewer.timing import log
from mountnav.viewer.tk_utils import bind_mousewheel, collapsible_panel, release_variables
from mountnav.viewer.variants import (
    DETECTIONS_ROOT, VariantId, collisions, discover_variants, suggested_root,
)
from mountnav.viewer.weights import (
    default_heads_ref, default_yolo_ref, discover_head_sets, discover_yolo,
    ref_of_label, resolve as resolve_weights,
)

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_PANEL = "#1a1a22"
_BTN = "#2a2a34"
_BTN_HOT = "#3a3a48"
_GO = "#204020"
_ACCENT = "#39ff6a"
_FAIL = "#ff6060"
_WARN = "#e0a040"

#: Preference key holding the whole `TargetSpec`. One key, not fifteen: the
#: spec is the unit that means something, and a half-restored one is a batch
#: nobody can explain afterwards.
SPEC_KEY = "target_spec"
#: Preference key for the rest of the form (scope, cache settings) - state
#: that steers a spec without being part of it.
FORM_KEY = "target_form"

#: Where "Save list" writes. Same directory `--frames` is normally pointed
#: at, same document shape `scripts/perception/label_targets.py` writes, so
#: a list from either producer is opened the same way.
FRAME_LISTS_DIR = Path("data/frame_lists")

_NONE = "(none)"
_SAME = "(same as select-from)"


def _fmt_int(value: float) -> str:
    return f"{int(round(value))}"


class TargetingScreen:
    def __init__(self, parent,
                 on_back: Callable[[], None],
                 on_start_frames: Callable[[FrameList], None],
                 episodes_root: Path = DEFAULT_EPISODES_ROOT,
                 labels_path: Path | None = None,
                 stage: str | None = None,
                 on_suggest_variant: Callable[[str], None] | None = None,
                 detections_root: Path = DETECTIONS_ROOT,
                 suggest_variant: str = "") -> None:
        self.episodes_root = Path(episodes_root)
        self.labels_path = (Path(labels_path) if labels_path is not None
                            else default_labels_path())
        self.stage = stage or default_stage()
        self.detections_root = Path(detections_root)
        self._on_back = on_back
        self._on_start_frames = on_start_frames
        self._on_suggest_variant = on_suggest_variant

        self._prefs = load_prefs()
        self._spec = TargetSpec.from_dict(self._prefs.get(SPEC_KEY) or {})
        self._form = dict(self._prefs.get(FORM_KEY) or {})
        self._variants = discover_variants(self.detections_root)
        self._by_label = {v.label: v for v in self._variants}
        self._collisions = collisions(self._variants)
        self._courses: list[Course] = []
        self._planned: list[dict] = []
        self._job = None
        self._events: queue.Queue = queue.Queue()
        self._poll_id = None
        self._alive = True

        self.frame = tk.Frame(parent, bg=_BG)
        self._build_header()

        outer = tk.Frame(self.frame, bg=_BG)
        outer.pack(fill="both", expand=True, padx=8)
        canvas = tk.Canvas(outer, bg=_BG, highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        body = tk.Frame(canvas, bg=_BG)
        body.bind("<Configure>",
                  lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        bind_mousewheel(canvas)
        self._body = body

        self._build_model_panel(suggest_variant)
        self._build_scope_panel()
        self._build_mix_panel()
        self._build_plan_panel()
        self._build_cache_panel()

        self._render_scope_note()
        self._poll()

    # -- teardown -------------------------------------------------------------

    def destroy(self) -> None:
        """Frame, Tcl variables, poll timer - and any running subprocess.

        A GPU pass outliving the screen that started it would be a job with
        no cancel button and no output anywhere, which is worse than losing
        it: `_on_back` refuses to leave while one runs, so reaching here
        with a live job means the app itself is tearing down."""
        self._alive = False
        if self._poll_id is not None:
            try:
                self.frame.after_cancel(self._poll_id)
            except tk.TclError:
                pass
        if self._job is not None and self._job.running:
            log("targeting: cancelling the running cache job on teardown")
            self._job.cancel()
        release_variables(self)
        for name in ("_weight_vars", "_param_vars", "_group_vars"):
            # getattr: a screen that failed partway through construction
            # still has to tear down cleanly rather than raising over a
            # missing attribute and leaking everything built before it
            release_variables(getattr(self, name, {}))
        self.frame.destroy()

    # -- small widget helpers -------------------------------------------------

    def _panel(self, title: str, key: str, default_open: bool = True) -> tk.Frame:
        return collapsible_panel(
            self._body, title, initial_open=bool(self._prefs.get(key, default_open)),
            on_toggle=lambda is_open, key=key: save_prefs({key: is_open}))

    @staticmethod
    def _dim(parent, text: str, size: int = 8, **kw) -> tk.Label:
        lbl = tk.Label(parent, text=text, font=("monospace", size), fg=_FG_DIM,
                       bg=_BG, anchor="w", **kw)
        lbl.pack(side="left")
        return lbl

    @staticmethod
    def _entry(parent, var, width: int = 6) -> tk.Entry:
        e = tk.Entry(parent, textvariable=var, width=width, bg=_PANEL, fg=_FG,
                     insertbackground=_FG)
        e.pack(side="left", padx=(3, 8))
        return e

    @staticmethod
    def _check(parent, text: str, var, command=None, fg: str = _FG_DIM) -> tk.Checkbutton:
        c = tk.Checkbutton(parent, text=text, variable=var, command=command,
                           font=("monospace", 9), fg=fg, bg=_BG,
                           activebackground=_BG, activeforeground=_FG,
                           selectcolor=_PANEL, highlightthickness=0, bd=0)
        c.pack(side="left")
        return c

    @staticmethod
    def _button(parent, text: str, command, bg: str = _BTN, **kw) -> tk.Button:
        b = tk.Button(parent, text=text, command=command, bg=bg, fg=_FG,
                      activebackground=_BTN_HOT, **kw)
        b.pack(side="left", padx=(0, 6))
        return b

    @staticmethod
    def _combo(parent, var, values, on_change=None, width: int = 30) -> ttk.Combobox:
        """Editable, not readonly: a ref for a checkpoint a training run has
        not written yet still has to be typeable."""
        combo = ttk.Combobox(parent, textvariable=var, values=values, width=width)
        combo.pack(side="left", padx=(3, 8))
        if on_change is not None:
            combo.bind("<<ComboboxSelected>>", lambda _e: on_change())
        return combo

    @staticmethod
    def _row(parent) -> tk.Frame:
        row = tk.Frame(parent, bg=_BG, padx=8, pady=2)
        row.pack(fill="x")
        return row

    # -- header ---------------------------------------------------------------

    def _build_header(self) -> None:
        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        top.pack(fill="x")
        tk.Label(top, text="targeted frame selection", fg=_FG, bg=_BG,
                 font=("monospace", 12, "bold")).pack(side="left")
        tk.Button(top, text="< Back", command=self._back, bg=_BTN, fg=_FG,
                  activebackground=_BTN_HOT).pack(side="right")
        self.status = tk.Label(self.frame, text="", font=("monospace", 9),
                               fg=_FG_DIM, bg=_BG, anchor="w", padx=8,
                               justify="left", wraplength=1000)
        self.status.pack(fill="x")

    def _back(self) -> None:
        if self._job is not None and self._job.running:
            self._say("a cache job is still running - Cancel it first, or let "
                      "it finish", _FAIL)
            return
        self._remember()
        self._on_back()

    def _say(self, text: str, fg: str = _FG_DIM) -> None:
        if self._alive:
            self.status.configure(text=text, fg=fg)

    # -- 1. model / variant selection -----------------------------------------

    def _build_model_panel(self, suggest_variant: str) -> None:
        panel = self._panel("detector + variant", "panel_open_target_model")
        labels = [v.label for v in self._variants]

        row = self._row(panel)
        self._dim(row, "select from", width=13)
        self.select_var = tk.StringVar(
            value=self._label_for(self._spec.variant) or self._default_label())
        combo = ttk.Combobox(row, textvariable=self.select_var, values=labels,
                             state="readonly", width=74)
        combo.pack(side="left", padx=(0, 8))
        # the scope below is derived from THIS variant's episode list - the
        # two generations cover different episodes (86 vs 3 while a
        # candidate is still being observed), so a stale list is a scope
        # that silently includes episodes the chosen detector never saw
        combo.bind("<<ComboboxSelected>>", self._on_select_variant)
        self._dim(row, "the operating point frames are chosen against")

        row = self._row(panel)
        self._dim(row, "compare with", width=13)
        self.open_var = tk.StringVar(
            value=self._label_for(self._spec.open_variant) or _NONE)
        ttk.Combobox(row, textvariable=self.open_var, values=[_NONE, *labels],
                     state="readonly", width=74).pack(side="left", padx=(0, 8))
        self._dim(row, "second variant - `marginal` is their disagreement")

        # The variant frames are SUGGESTED from is a separate choice from the
        # one they are SELECTED from, and it has to be: comparing a candidate
        # detector against the operating one means labelling frames the
        # operating one picked while being shown what the candidate proposes.
        row = self._row(panel)
        self._dim(row, "suggest from", width=13)
        self.suggest_var = tk.StringVar(
            value=self._label_for(suggest_variant) or _SAME)
        ttk.Combobox(row, textvariable=self.suggest_var, values=[_SAME, *labels],
                     state="readonly", width=74).pack(side="left", padx=(0, 8))
        self._button(row, "Apply", self._apply_suggest)

        if self._collisions:
            names = ", ".join(sorted(self._collisions))
            body = tk.Frame(panel, bg=_BG, padx=8, pady=4)
            body.pack(fill="x")
            tk.Label(body, fg=_WARN, bg=_BG, font=("monospace", 8), anchor="w",
                     justify="left", wraplength=980,
                     text=("SAME NAME, DIFFERENT DETECTOR: " + names +
                           " - emit.py derives a variant's directory name from "
                           "its SelectParams only, so two detector generations "
                           "collide on it. Every entry above carries the "
                           "weights fingerprint from meta.json; go by that, "
                           "not by the name.")).pack(fill="x")
        if not self._variants:
            body = tk.Frame(panel, bg=_BG, padx=8, pady=4)
            body.pack(fill="x")
            tk.Label(body, text=f"no emitted detections under {self.detections_root}"
                                " - run the cache panel below first",
                     fg=_FAIL, bg=_BG, font=("monospace", 8)).pack(side="left")

    def _on_select_variant(self, _event=None) -> None:
        """Re-derive everything downstream of which variant is being
        selected from."""
        episodes = self._all_episodes()
        self.episode_combo.configure(values=episodes)
        if self.episode_var.get() not in episodes:
            self.episode_var.set(episodes[0] if episodes else "")
        self._render_scope_note()

    def _default_label(self) -> str:
        """What to preselect on a first-ever open: the stage's own root at
        the documented operating point (`suggestions.DEFAULT_VARIANT`).

        Not "the newest", and not "the only one under some other root" - a
        blank box is better than a guess between two detector generations.
        The preselection is safe precisely because it is not a guess: it is
        the one variant the project already names as its operating point,
        and its fingerprint is rendered in the box alongside it."""
        want = f"{self.stage}/{DEFAULT_VARIANT}"
        return next((v.label for v in self._variants if v.ref == want), "")

    def _label_for(self, ref: str) -> str:
        for v in self._variants:
            if v.ref == ref:
                return v.label
        return ""

    def _ref_of(self, label: str) -> str:
        v = self._by_label.get(label)
        return v.ref if v is not None else ""

    def _selected_variant(self) -> VariantId | None:
        return self._by_label.get(self.select_var.get())

    def _apply_suggest(self) -> None:
        """Point the labeling screens' proposal queue at a variant, live."""
        if self._on_suggest_variant is None:
            self._say("no suggestion sink wired up", _FAIL)
            return
        chosen = self.suggest_var.get()
        ref = self._ref_of(self.select_var.get()) if chosen == _SAME \
            else self._ref_of(chosen)
        if not ref:
            self._say("pick a variant to suggest from first", _FAIL)
            return
        self._on_suggest_variant(ref)
        save_prefs({"suggest_variant": ref})
        self._say(f"proposals now come from {ref}", _ACCENT)

    # -- 2. scope -------------------------------------------------------------

    def _build_scope_panel(self) -> None:
        panel = self._panel("scope", "panel_open_target_scope")

        row = self._row(panel)
        self.scope_var = tk.StringVar(value=str(self._form.get("scope", "all")))
        for value, text in (("all", "all episodes"), ("course", "one course"),
                            ("episode", "one episode")):
            tk.Radiobutton(row, text=text, variable=self.scope_var, value=value,
                           command=self._render_scope_note, font=("monospace", 9),
                           fg=_FG_DIM, bg=_BG, activebackground=_BG,
                           activeforeground=_FG, selectcolor=_PANEL,
                           highlightthickness=0, bd=0).pack(side="left", padx=(0, 6))
        self._dim(row, "   groups:", 9)
        self._group_vars: dict[str, tk.BooleanVar] = {}
        saved_groups = set(self._form.get("groups") or GROUPS)
        for g in GROUPS:
            var = tk.BooleanVar(value=g in saved_groups)
            self._check(row, g, var, command=self._render_scope_note)
            self._group_vars[g] = var

        row = self._row(panel)
        self._dim(row, "course", width=13)
        self.course_var = tk.StringVar(value=str(self._form.get("course", "")))
        self.course_combo = ttk.Combobox(row, textvariable=self.course_var,
                                         values=[], state="readonly", width=52)
        self.course_combo.pack(side="left", padx=(0, 8))
        self.course_combo.bind("<<ComboboxSelected>>",
                               lambda _e: self._render_scope_note())
        self._button(row, "Group courses", self._group_courses)
        # Why this is a button and not automatic: it reads 95 ticks.jsonl.
        self._dim(row, "reads every episode's trajectory - a few seconds")

        row = self._row(panel)
        self._dim(row, "episode", width=13)
        self.episode_var = tk.StringVar(value=str(self._form.get("episode", "")))
        self.episode_combo = ttk.Combobox(row, textvariable=self.episode_var,
                                          values=self._all_episodes(),
                                          state="readonly", width=52)
        self.episode_combo.pack(side="left", padx=(0, 8))
        self.episode_combo.bind("<<ComboboxSelected>>",
                                lambda _e: self._render_scope_note())

        self.scope_note = tk.Label(panel, text="", font=("monospace", 8),
                                   fg=_FG_DIM, bg=_BG, anchor="w",
                                   justify="left", wraplength=980, padx=8)
        self.scope_note.pack(fill="x", pady=(0, 4))

    def _all_episodes(self) -> list[str]:
        """Episodes the SELECTED variant has detections for, falling back to
        whatever is on disk. The two differ exactly when the cache is behind,
        which is the case the cache panel exists for - so the fallback names
        the episodes that still need observing rather than hiding them."""
        v = self._selected_variant() if hasattr(self, "select_var") else None
        if v is not None and v.episodes():
            return v.episodes()
        if not self.episodes_root.is_dir():
            return []
        return sorted(d.name for d in self.episodes_root.iterdir()
                      if (d / "ticks.jsonl").exists())

    def _scope_episodes(self) -> list[str]:
        """The explicit episode list the whole screen operates on."""
        wanted = {g for g, v in self._group_vars.items() if v.get()}
        scope = self.scope_var.get()
        if scope == "episode":
            name = self.episode_var.get().strip()
            return [name] if name else []
        if scope == "course":
            chosen = self.course_var.get()
            course = next((c for c in self._courses
                           if chosen.startswith(c.name)), None)
            names = list(course.episodes) if course is not None else []
        else:
            names = self._all_episodes()
        return [n for n in names if not wanted or group_of(n) in wanted]

    def _render_scope_note(self, *_args) -> None:
        names = self._scope_episodes()
        by_group: dict[str, int] = {}
        for n in names:
            by_group[group_of(n)] = by_group.get(group_of(n), 0) + 1
        detail = ", ".join(f"{k} {v}" for k, v in sorted(by_group.items()))
        if not self._courses and self.scope_var.get() == "course":
            detail = "press 'Group courses' first"
        self.scope_note.configure(
            text=f"{len(names)} episode(s){': ' + detail if detail else ''}",
            fg=_FG_DIM if names else _WARN)

    def _group_courses(self) -> None:
        self._say("grouping episodes by trajectory centroid...")
        self._run_worker(self._group_courses_worker)

    def _group_courses_worker(self, post) -> None:
        # the shared, process-memoised centroid pass (`viewer/courses.py`) -
        # the picker's course filter reads the same one, so the two screens
        # cannot disagree about which course an episode is on, and whichever
        # is opened second pays nothing
        post("courses", group_courses(
            centroids(self.episodes_root, progress=lambda m: post("progress", m))))

    def _courses_ready(self, courses: list[Course]) -> None:
        self._courses = courses
        labels = load_labels(self.labels_path)
        coverage = label_coverage(courses, labels)
        # least-covered first, and the count is IN the entry: the two courses
        # at zero against a median of 54+ were invisible to every
        # episode-level count on the picker, so a listing that does not lead
        # with coverage reproduces exactly the blind spot this replaced.
        values = [f"{c.name}  ({len(c.episodes)} ep, {n} labels, {eps} labelled)"
                  for c, n, eps in coverage]
        self.course_combo.configure(values=values)
        if self.course_var.get() not in values and values:
            self.course_var.set(values[0])
        empty = [c.name for c, n, _e in coverage if n == 0]
        self._say(f"{len(courses)} courses"
                  + (f"; ZERO labels on {', '.join(empty)}" if empty
                     else "; every course carries labels"),
                  _WARN if empty else _ACCENT)
        self._render_scope_note()

    # -- 3. the mix -----------------------------------------------------------

    def _build_mix_panel(self) -> None:
        panel = self._panel("criteria + mix", "panel_open_target_mix")
        tk.Label(panel, padx=8, bg=_BG, fg=_FG_DIM, font=("monospace", 8),
                 anchor="w", justify="left", wraplength=980,
                 text=("weight 0 = not in the batch. Shares are normalised, so "
                       "60/25/15 and 6/2.5/1.5 are the same mix.")).pack(fill="x")
        self._weight_vars: dict[str, tk.StringVar] = {}
        self._param_vars: dict[str, tk.StringVar] = {}
        for name, crit in sorted(criteria().items()):
            row = self._row(panel)
            var = tk.StringVar(value=_fmt_int(100 * self._spec.mix.get(name, 0.0)))
            self._weight_vars[name] = var
            self._entry(row, var, 4)
            tk.Label(row, text=name, font=("monospace", 9, "bold"), fg=_FG,
                     bg=_BG, width=13, anchor="w").pack(side="left")
            for key, default in sorted(crit.params.items()):
                self._dim(row, key)
                pvar = tk.StringVar(value=str(
                    (self._spec.params.get(name) or {}).get(key, default)))
                self._param_vars[f"{name}.{key}"] = pvar
                self._entry(row, pvar, 4)
            tk.Label(panel, text=f"        {crit.doc}", font=("monospace", 8),
                     fg=_FG_DIM, bg=_BG, anchor="w", justify="left",
                     padx=8, wraplength=940).pack(fill="x")

        row = self._row(panel)
        self.count_var = tk.StringVar(value=str(self._spec.count))
        self._dim(row, "total")
        self._entry(row, self.count_var, 6)
        self.cap_var = tk.StringVar(value=str(self._spec.max_per_episode))
        self._dim(row, "max/episode")
        self._entry(row, self.cap_var, 5)
        self.gap_var = tk.StringVar(value=str(self._spec.min_gap))
        self._dim(row, "min gap")
        self._entry(row, self.gap_var, 5)
        self._dim(row, "frames - 45 Hz, so 10 in a row are near-duplicates")

        row = self._row(panel)
        self.exclude_var = tk.BooleanVar(value=self._spec.exclude_labelled)
        self._check(row, "skip already-labelled frames", self.exclude_var)
        self.backfill_var = tk.BooleanVar(value=self._spec.backfill)
        self._check(row, "backfill a short category from the same episode",
                    self.backfill_var)

    # -- 4. plan --------------------------------------------------------------

    def _build_plan_panel(self) -> None:
        panel = self._panel("plan", "panel_open_target_plan")
        row = self._row(panel)
        self._button(row, "Plan", self._plan, bg=_BTN)
        self.start_btn = self._button(row, "Label these frames", self._start,
                                      bg=_GO, state="disabled")
        self.save_btn = self._button(row, "Save list", self._save,
                                     state="disabled")
        self._dim(row, "name")
        self.name_var = tk.StringVar(
            value=str(self._form.get("list_name", "targets")))
        self._entry(row, self.name_var, 24)

        self.report = tk.Text(panel, height=13, bg=_PANEL, fg=_FG,
                              font=("monospace", 8), relief="flat",
                              insertbackground=_FG, wrap="none")
        self.report.pack(fill="x", padx=8, pady=(2, 6))
        self.report.configure(state="disabled")

    def _write_report(self, text: str) -> None:
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        self.report.insert("1.0", text)
        self.report.configure(state="disabled")

    def _build_spec(self) -> tuple[TargetSpec | None, str]:
        """`(spec, error)` from the form. Never raises and never guesses -
        an unparseable field names itself rather than falling back to a
        default, since a silently-defaulted mix is a batch that does not
        select what the screen says it does.

        The two failures are kept apart on purpose. A field that does not
        PARSE yields no spec: there is nothing to build. A spec that parses
        but does not VALIDATE (`marginal` with no second variant, a scope
        that resolves to nothing) is still returned alongside its problems -
        it cannot be planned on, but it is what the user typed, and
        `_remember` has to be able to store it. Dropping it instead meant a
        form abandoned mid-edit came back empty next session."""
        try:
            raw = {name: float(var.get())
                   for name, var in self._weight_vars.items()
                   if float(var.get()) > 0}
        except ValueError:
            return None, "criterion weights must be numbers"
        # Normalised here, not left raw: the form takes percentages (60/25/15
        # reads as what it means) while `TargetSpec.mix` is shares summing to
        # 1, so a stored spec is canonical - two specs written from
        # 60/25/15 and 6/2.5/1.5 compare equal, and the field round-trips
        # back into the form as the same percentages. Storing the raw
        # numbers instead put 8000 in a box that had been typed as 80.
        total = sum(raw.values())
        mix = {k: v / total for k, v in raw.items()} if total > 0 else {}
        params: dict[str, dict] = {}
        for key, var in self._param_vars.items():
            name, _, pkey = key.partition(".")
            if name not in mix:
                continue
            default = criteria()[name].params.get(pkey)
            try:
                params.setdefault(name, {})[pkey] = (
                    int(float(var.get())) if isinstance(default, int)
                    else float(var.get()))
            except ValueError:
                return None, f"{name}.{pkey} must be a number"
        try:
            count = int(self.count_var.get())
            cap = int(self.cap_var.get())
            gap = int(self.gap_var.get())
        except ValueError:
            return None, "total / max-per-episode / min-gap must be integers"
        spec = TargetSpec(
            mix=mix, params=params,
            variant=self._ref_of(self.select_var.get()),
            open_variant=self._ref_of(self.open_var.get()),
            episodes=tuple(self._scope_episodes()),
            count=count, max_per_episode=cap, min_gap=gap,
            exclude_labelled=bool(self.exclude_var.get()),
            backfill=bool(self.backfill_var.get()))
        problems = spec.validate()
        if not spec.variant:
            problems.insert(0, "pick a variant to select from")
        if not spec.episodes:
            problems.append("the scope resolves to no episodes")
        return spec, "; ".join(problems)

    def _plan(self) -> None:
        spec, error = self._build_spec()
        if spec is None or error:
            self._say(error, _FAIL)
            return
        self._remember(spec)
        variant = self._by_label[self.select_var.get()]
        open_v = self._by_label.get(self.open_var.get())
        already: set[tuple[str, int]] = set()
        if spec.exclude_labelled:
            already = {(Path(r["episode"]).name, int(r["frame_idx"]))
                       for r in load_labels(self.labels_path)}
        self.start_btn.configure(state="disabled")
        self.save_btn.configure(state="disabled")
        self._say(f"planning over {len(spec.episodes)} episodes...")

        def work(post) -> None:
            frames, report = plan(
                spec, variant.path, self.episodes_root, already=already,
                open_variant_dir=open_v.path if open_v is not None else None,
                episodes=list(spec.episodes),
                on_progress=lambda i, n, ep: post("progress",
                                                  f"{i + 1}/{n}  {ep}"))
            post("plan", (spec, variant, frames, report))

        self._run_worker(work)

    def _plan_ready(self, payload) -> None:
        spec, variant, frames, report = payload
        self._planned = frames
        lines = [f"variant   {variant.ref}   [{variant.fingerprint or 'no lineage'}]",
                 f"episodes  {report['episodes']} scanned"
                 + (f", {len(report['skipped'])} with no cache: "
                    f"{', '.join(report['skipped'][:6])}"
                    f"{' ...' if len(report['skipped']) > 6 else ''}"
                    if report["skipped"] else ""),
                 "",
                 "available BEFORE quotas (what the mix is asking of):"]
        for name, n in sorted(report["available"].items()):
            want = int(round(spec.count * spec.mix.get(name, 0)
                             / (sum(spec.mix.values()) or 1)))
            flag = "   <-- asking for more than exists" if want > n else ""
            lines.append(f"    {name:14s} {n:7d} candidates   want {want}{flag}")
        lines += ["", f"selected  {len(frames)} frames over "
                      f"{len({r['episode'] for r in frames})} episodes"]
        for name, n in sorted(report["by_criterion"].items()):
            if n:
                lines.append(f"    {name:14s} {n:7d}")
        if self._courses and frames:
            lines += ["", "per course:"]
            per_ep: dict[str, int] = {}
            for r in frames:
                per_ep[r["episode"]] = per_ep.get(r["episode"], 0) + 1
            for c in self._courses:
                n = sum(per_ep.get(e, 0) for e in c.episodes)
                if n:
                    lines.append(f"    {c.name:28s} {n:5d}")
        self._write_report("\n".join(lines))
        state = "normal" if frames else "disabled"
        self.start_btn.configure(state=state)
        self.save_btn.configure(state=state)
        self._say(f"{len(frames)} frames planned"
                  if frames else "the plan is empty - widen the scope, lower "
                                 "min-gap, or untick 'skip already-labelled'",
                  _ACCENT if frames else _WARN)

    def _frame_list(self) -> FrameList:
        return parse_frame_list(
            {"name": self.name_var.get().strip() or "targets",
             "frames": self._planned}, episodes_root=self.episodes_root)

    def _start(self) -> None:
        if not self._planned:
            self._say("nothing planned yet - press Plan", _FAIL)
            return
        self._remember()
        self._on_start_frames(self._frame_list())

    def _save(self) -> None:
        if not self._planned:
            self._say("nothing planned yet - press Plan", _FAIL)
            return
        spec, _error = self._build_spec()
        name = self.name_var.get().strip() or "targets"
        out = FRAME_LISTS_DIR / f"{name}.json"
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps({
                "name": name,
                "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                # the spec travels WITH the list: "what was this batch
                # selecting for" is the question a label set cannot answer
                # about itself six weeks later
                "criteria": spec.to_dict() if spec else {},
                "frames": self._planned}, indent=2))
        except OSError as exc:
            self._say(f"could not write {out}: {exc}", _FAIL)
            return
        self._remember()
        self._say(f"{len(self._planned)} frames -> {out}", _ACCENT)

    # -- 5. the cache ---------------------------------------------------------

    def _build_cache_panel(self) -> None:
        panel = self._panel("fill the cache (GPU)", "panel_open_target_cache",
                            default_open=False)
        tk.Label(panel, padx=8, bg=_BG, fg=_WARN, font=("monospace", 8),
                 anchor="w", justify="left", wraplength=980,
                 text=("observe is a GPU pass over every frame of the scope "
                       "above - do not start it while flying. It runs as a "
                       "subprocess in its own process group, so Cancel kills "
                       "the real work and not just a launcher.")).pack(fill="x")

        row = self._row(panel)
        self.observe_var = tk.BooleanVar(value=bool(self._form.get("observe", False)))
        self._check(row, "observe (stage 1->2, GPU)", self.observe_var, fg=_WARN)
        self.emit_var = tk.BooleanVar(value=bool(self._form.get("emit", True)))
        self._check(row, "emit (stage 2->4, cpu)", self.emit_var)
        self.force_var = tk.BooleanVar(value=False)
        self._check(row, "force (redo what already exists)", self.force_var)

        # Same discovery the timeline's v2 panel uses (`viewer.weights`), so
        # a detector compared on screen and a detector observed into a cache
        # are named by one spelling - these refs are exactly what
        # `run.py --yolo-weights` / `--head-template` take.
        row = self._row(panel)
        self._dim(row, "yolo", width=8)
        self.yolo_var = tk.StringVar(
            value=str(self._form.get("yolo_weights") or default_yolo_ref(self.stage)))
        self._combo(row, self.yolo_var, [w.label for w in discover_yolo(self.stage)],
                    self._render_weights_note)
        self._dim(row, "heads")
        self.head_var = tk.StringVar(
            value=str(self._form.get("head_template") or default_heads_ref(self.stage)))
        self._combo(row, self.head_var,
                    [w.label for w in discover_head_sets(self.stage)],
                    self._render_weights_note)
        self._button(row, "Derive roots", self._derive_roots)

        self.weights_note = tk.Label(panel, text="", font=("monospace", 8),
                                     fg=_FG_DIM, bg=_BG, anchor="w",
                                     justify="left", wraplength=980, padx=8)
        self.weights_note.pack(fill="x")
        self._render_weights_note()

        row = self._row(panel)
        self._dim(row, "obs root", width=8)
        self.obs_root_var = tk.StringVar(value=str(self._form.get("obs_root", "")))
        self._entry(row, self.obs_root_var, 30)
        self._dim(row, "det root")
        self.det_root_var = tk.StringVar(value=str(self._form.get("det_root", "")))
        self._entry(row, self.det_root_var, 30)
        self._dim(row, "blank = the stage default")

        row = self._row(panel)
        self._dim(row, "floors", width=8)
        self.floor_cur_var = tk.StringVar(value=str(self._form.get("floor_current", "")))
        self._entry(row, self.floor_cur_var, 6)
        self.floor_next_var = tk.StringVar(value=str(self._form.get("floor_next", "")))
        self._entry(row, self.floor_next_var, 6)
        self._dim(row, "patch")
        self.patch_var = tk.StringVar(value=str(self._form.get("patch_min_score", "")))
        self._entry(row, self.patch_var, 6)
        self._dim(row, "current / next / patch-min-score - blank = emit.py's own")

        row = self._row(panel)
        self.run_btn = self._button(row, "Run for this scope", self._run_cache, bg=_GO)
        self.cancel_btn = self._button(row, "Cancel", self._cancel_cache,
                                       state="disabled")
        self.cache_status = tk.Label(row, text="idle", font=("monospace", 9),
                                     fg=_FG_DIM, bg=_BG)
        self.cache_status.pack(side="left", padx=8)

        self.cache_log = tk.Text(panel, height=10, bg="#0a0a0e", fg=_FG_DIM,
                                 font=("monospace", 8), relief="flat", wrap="none")
        self.cache_log.pack(fill="x", padx=8, pady=(2, 6))
        self.cache_log.configure(state="disabled")

    def _weights_refs(self) -> tuple[str, str]:
        return ref_of_label(self.yolo_var.get()), ref_of_label(self.head_var.get())

    def _render_weights_note(self) -> None:
        """Name the checkpoints an observe pass would actually run, md5s
        included - the same fingerprints the resulting cache will record in
        its `meta.json` lineage, so the two can be matched up afterwards."""
        yolo_ref, head_ref = self._weights_refs()
        yolo = resolve_weights(yolo_ref, self.stage)
        heads = resolve_weights(head_ref, self.stage)
        ok = yolo.exists and heads.exists
        self.weights_note.configure(
            text=f"observe would run:  {yolo.describe()}   +   {heads.describe()}",
            fg=_FG_DIM if ok else _FAIL)

    def _derive_roots(self) -> None:
        """Roots named after the DETECTOR, which is the hole in variant
        identity: `emit.py` names a variant directory from its SelectParams
        alone, so a second detector with the same thresholds lands on a
        byte-identical name. The root is the only part of the path left that
        can carry the generation, so it is derived from the weights instead
        of typed."""
        root = suggested_root(self.stage, self._weights_refs()[0])
        self.obs_root_var.set(f"data/observations/{root}")
        self.det_root_var.set(f"data/detections/{root}")
        self._say(f"roots derived from {Path(self._weights_refs()[0]).name}: {root}"
                  + ("" if root != self.stage else
                     " (the default weights, so the stage's own root)"),
                  _ACCENT)

    def _float_or_none(self, var) -> float | None:
        text = var.get().strip()
        return float(text) if text else None

    def _run_cache(self) -> None:
        if self._job is not None and self._job.running:
            self._say("a cache job is already running", _FAIL)
            return
        episodes = self._scope_episodes()
        if not episodes:
            self._say("the scope resolves to no episodes", _FAIL)
            return
        if not (self.observe_var.get() or self.emit_var.get()):
            self._say("tick observe, emit, or both", _FAIL)
            return
        try:
            floors = (self._float_or_none(self.floor_cur_var),
                      self._float_or_none(self.floor_next_var),
                      self._float_or_none(self.patch_var))
        except ValueError:
            self._say("floors and patch-min-score must be numbers", _FAIL)
            return
        weights = default_model("yolo", self.stage)
        if self.observe_var.get() and not weights.exists():
            log(f"targeting: observing with {self.yolo_var.get()} "
                f"(stage default {weights} is absent)")
        self._remember()
        self._job = build_job(
            episodes, self.stage,
            observe=bool(self.observe_var.get()), emit=bool(self.emit_var.get()),
            obs_root=self.obs_root_var.get().strip() or None,
            out_root=self.det_root_var.get().strip() or None,
            yolo_weights=self._weights_refs()[0] or None,
            head_template=self._weights_refs()[1] or None,
            floor_current=floors[0], floor_next=floors[1],
            patch_min_score=floors[2], force=bool(self.force_var.get()))
        self._log_cache(f"scope: {len(episodes)} episodes")
        for step in self._job.steps:
            self._log_cache(f"will run: {step.shown}")
        self.run_btn.configure(state="disabled")
        self.cancel_btn.configure(state="normal")
        self.cache_status.configure(text="running", fg=_WARN)
        post = self._events.put
        self._job.start(on_line=lambda line: post(("cache_line", line)),
                        on_done=lambda code: post(("cache_done", code)))

    def _cancel_cache(self) -> None:
        if self._job is None or not self._job.running:
            self._say("no cache job is running", _FAIL)
            return
        self.cache_status.configure(text="cancelling...", fg=_WARN)
        self._log_cache("CANCEL requested")
        threading.Thread(target=self._job.cancel, daemon=True).start()

    def _log_cache(self, line: str) -> None:
        self.cache_log.configure(state="normal")
        self.cache_log.insert("end", line + "\n")
        # bounded: a full observe pass prints thousands of lines and an
        # unbounded Tk Text holding them is a slow screen by the end of it
        if int(self.cache_log.index("end-1c").split(".")[0]) > 400:
            self.cache_log.delete("1.0", "200.0")
        self.cache_log.see("end")
        self.cache_log.configure(state="disabled")

    def _cache_done(self, code) -> None:
        self.run_btn.configure(state="normal")
        self.cancel_btn.configure(state="disabled")
        if code is None or (self._job is not None and self._job.cancelled):
            self.cache_status.configure(text="cancelled", fg=_WARN)
        elif code:
            self.cache_status.configure(text=f"failed (exit {code})", fg=_FAIL)
        else:
            self.cache_status.configure(text="done", fg=_ACCENT)
            # a fresh emit is a new variant directory; the combo boxes above
            # were built from what existed when the screen opened
            self._say("cache written - reopen this screen to pick up new "
                      "variants", _ACCENT)

    # -- worker plumbing ------------------------------------------------------

    def _run_worker(self, work: Callable[[Callable], None]) -> None:
        """Run `work(post)` off the UI thread. `post(kind, payload)` queues
        an event; nothing in a worker may touch Tk."""
        def post(kind: str, payload=None) -> None:
            self._events.put((kind, payload))

        def target() -> None:
            try:
                work(post)
            except Exception as exc:                      # noqa: BLE001
                post("error", f"{type(exc).__name__}: {exc}")

        threading.Thread(target=target, daemon=True).start()

    def _poll(self) -> None:
        """Drain worker events on the UI thread.

        A queue polled from here rather than `after()` called from the worker:
        Tk is not thread-safe and `after` from another thread is only
        accidentally safe, while a job that outlives its screen would then be
        scheduling callbacks against a destroyed widget."""
        if not self._alive:
            return
        handlers = {"progress": lambda p: self._say(str(p)),
                    "courses": self._courses_ready,
                    "plan": self._plan_ready,
                    "cache_line": lambda p: self._log_cache(str(p)),
                    "cache_done": self._cache_done,
                    "error": lambda p: self._say(str(p), _FAIL)}
        while True:
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                handlers[kind](payload)
            except tk.TclError:
                return               # torn down between the check and here
            except Exception as exc:                      # noqa: BLE001
                # a handler that raises must not take the poll loop with it -
                # the loop dying is a screen that silently stops responding
                # to its own worker, which reads as a hung button
                log(f"targeting: {kind} handler failed: {exc!r}")
                self._say(f"{kind}: {type(exc).__name__}: {exc}", _FAIL)
        try:
            self._poll_id = self.frame.after(120, self._poll)
        except tk.TclError:
            self._alive = False

    # -- persistence ----------------------------------------------------------

    def _remember(self, spec: TargetSpec | None = None) -> None:
        """The spec plus the form around it, written when something is
        actually used (plan / start / save / run), never per keystroke - a
        half-typed weight must not become next session's default."""
        if spec is None:
            spec, _error = self._build_spec()
        values = {FORM_KEY: {
            "scope": self.scope_var.get(),
            "groups": [g for g, v in self._group_vars.items() if v.get()],
            "course": self.course_var.get(),
            "episode": self.episode_var.get(),
            "list_name": self.name_var.get(),
            "observe": bool(self.observe_var.get()),
            "emit": bool(self.emit_var.get()),
            "yolo_weights": self._weights_refs()[0],
            "head_template": self._weights_refs()[1],
            "obs_root": self.obs_root_var.get(),
            "det_root": self.det_root_var.get(),
            "floor_current": self.floor_cur_var.get(),
            "floor_next": self.floor_next_var.get(),
            "patch_min_score": self.patch_var.get(),
        }}
        if spec is not None:
            # `episodes` is deliberately dropped from the REMEMBERED spec: it
            # is the resolved scope, and restoring it would silently pin a
            # future session to today's episode list while the scope radio
            # says "all episodes".
            values[SPEC_KEY] = {**spec.to_dict(), "episodes": []}
        save_prefs(values)
