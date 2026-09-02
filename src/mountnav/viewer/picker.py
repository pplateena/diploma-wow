"""Episode picker screen - lists every discovered episode with its labeled/
total frame count, checkboxes to include/exclude it from the random-batch
sampling pool ("select/select all auto and deselect not needed files"),
and a per-row button to open one episode in the timeline screen.

## Filtering by course (2026-08-26)

Label coverage is lumpy **by course**, and an episode list cannot show that.
Measured over the 98 recorded episodes, 2026-08-26: **26 courses, six of
them with zero labels** - `wild_preserve_stalom` alone is 26 episodes with
none, while its `_advanced` variant (one episode) holds 52. Grouped more
coarsely, by trajectory alone, it is 21 courses and two at zero. Either way
the gap is a fact about courses that no per-episode count produces. So the
filter panel has a course row, listing every course least-labelled first
with its own label count next to it - the coverage gap is stated where the
decision to label is made, not in a separate report.

**One predicate, three consumers.** The course selection is folded into
`_episode_filter_excluded`, which the episode list, the random batch and the
label review all already went through. Three separate course filters could
disagree about which course an episode is on, and that disagreement would be
invisible - a batch quietly drawn from a different set than the one the
screen is showing.

Course identity itself is resolved once, in `viewer/courses.py`: curated
where `data/course_plan.json` has an answer, inferred from the trajectory
centroid for whatever it does not name, and marked `~` wherever it was
inferred. How much falls to the fallback moves with the plan file - it was
45 of 98 episodes at 14:00 on 2026-08-26 and 0 of 98 at 14:40, after
tooling filled the eval flights in - which is exactly why the source is
shown per row rather than assumed. See that module for the measurements.
"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable

import json

from mountnav.recorder.plan import DEFAULT_PLAN_PATH
from mountnav.stages import default_model, default_stage, load_stages
from mountnav.viewer.courses import (
    NO_SOURCE, PLAN, UNKNOWN_COURSE, CourseId, CourseRow, centroids,
    course_rows, group_courses, near_duplicate_names, plan_courses,
    resolve_courses,
)
from mountnav.viewer.episodes import (
    DEFAULT_EPISODES_ROOT, default_labels_path, discover_episodes, label_count,
)
from mountnav.viewer.label_filter import (
    NONE_CLASS, SKIP_CLASS, UNSET_OCCLUSION, UNSET_TRAVERSE, LabelFilter,
    matching_frames,
)
from mountnav.viewer.tk_utils import release_variables
from mountnav.viewer.timing import count_widgets, enabled as timing_enabled, log, step
from mountnav.viewer.labels_io import (
    CURRENT, NEXT, OCCLUSIONS, TRAVERSABILITY, load_labels,
)
from mountnav.viewer.prefs import load_prefs, save_prefs
from mountnav.viewer.suggestions import find_variant_dir
from mountnav.viewer.sampling import (
    DEFAULT_SECTION_MIX, build_pool, episode_sections, plan_batch, sample_pool,
)

#: Episode exclusions survive leaving and re-entering the picker. The screen
#: is destroyed on every navigation (ViewerApp._swap), so instance state was
#: lost each time a batch was started - which meant re-ticking the same
#: exclusions on every return.
_EXCLUDED: set[str] = set()
from mountnav.viewer.tk_utils import bind_mousewheel, collapsible_panel

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_ACCENT = "#39ff6a"
_FAIL = "#ff6060"
_WARN = "#e0a040"


class _CheckToggle:
    """A plain clickable Label standing in for `tk.Checkbutton` - on Linux,
    GTK theme engines (Fedora's included) frequently draw the native
    indicator glyph in a fixed color the theme controls, which `tk.
    Checkbutton`'s `selectcolor`/`fg` options can't reliably override,
    making the checkmark invisible against a dark background (reported
    live, 2026-08-18: "black on black"). Drawing the glyph ourselves as
    label text sidesteps native theme rendering entirely - full, portable
    control over its color.

    No Tk variable trace is used to stay in sync with external changes
    (e.g. "Select all") - a trace callback would try to `.configure()` a
    since-destroyed Label after the next `refresh()` rebuilds every row,
    since the underlying `BooleanVar`s persist across refreshes but the
    widgets don't. Callers that mutate the variable directly must call
    `.render()` afterward instead (see `PickerScreen._set_all`)."""

    def __init__(self, parent, variable: tk.BooleanVar) -> None:
        self.var = variable
        self.label = tk.Label(parent, font=("monospace", 13), bg=_BG, cursor="hand2")
        self.label.bind("<Button-1>", self._on_click)
        self.render()

    def _on_click(self, _event=None) -> None:
        self.var.set(not self.var.get())
        self.render()

    def render(self) -> None:
        checked = self.var.get()
        self.label.configure(text="[x]" if checked else "[ ]",
                              fg=_ACCENT if checked else _FG_DIM)

    def pack(self, **kw) -> None:
        self.label.pack(**kw)


class PickerScreen:
    def __init__(self, parent, on_start_random_batch: Callable[[list, Path], None],
                 on_open_timeline: Callable[[Path, bool], None],
                 on_start_label_review: Callable[[list, Path, str], None],
                 episodes_root: Path = DEFAULT_EPISODES_ROOT,
                 labels_path: Path | None = None,
                 stage: str | None = None,
                 on_stage_change: Callable[[str], None] | None = None,
                 on_open_targeting: Callable[[], None] | None = None,
                 v2_variant: str | None = None,
                 plan_path: Path = DEFAULT_PLAN_PATH) -> None:
        self.episodes_root = episodes_root
        self.labels_path = (Path(labels_path) if labels_path is not None
                            else default_labels_path())
        # The course registry, threaded through rather than re-read from a
        # hardcoded relative path in three places (it was, and the three did
        # not even agree on repo-root-anchored vs cwd-relative). A test can
        # then point at its own plan instead of the real curated one.
        self.plan_path = Path(plan_path)
        self.stage = stage or default_stage()
        self._on_stage_change = on_stage_change
        self._on_open_targeting = on_open_targeting
        # which emitted variant the app is actually suggesting from. Passed
        # in rather than re-derived: this panel used to call
        # `find_variant_dir(stage)` with no variant and could therefore name
        # a DIFFERENT variant than the one the labeling screen was using -
        # a note that is confidently wrong about the generation is worse
        # than no note at all.
        self._v2_variant = v2_variant
        self._on_start_random_batch = on_start_random_batch
        self._on_open_timeline = on_open_timeline
        self._on_start_label_review = on_start_label_review
        self._checked: dict[Path, tk.BooleanVar] = {}
        self._toggles: dict[Path, _CheckToggle] = {}
        # course identity per episode + the filter's per-course checkboxes.
        # The vars outlive each `refresh()` (which rebuilds the widgets) so a
        # click on one filter cannot silently reset the others - and so a
        # refresh does not register 28 fresh Tcl variables every time, the
        # leak `destroy()` below exists for.
        self._course_of: dict[str, CourseId] = {}
        self._course_rows: list[CourseRow] = []
        self._ef_course: dict[str, tk.BooleanVar] = {}
        # Whatever was last used - loaded once, up front, so every panel
        # built below (episode filters, batch, review labels) can restore
        # its own settings from the same snapshot.
        self._prefs = load_prefs()

        self.frame = tk.Frame(parent, bg=_BG)

        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=8)
        top.pack(fill="x")
        tk.Label(top, text="MountNav labeler / viewer", font=("monospace", 12, "bold"),
                 fg=_FG, bg=_BG).pack(side="left")
        tk.Button(top, text="Refresh", command=self.refresh, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="right")

        # stage switcher - changes the label file AND the detector panel's
        # model defaults together (see ViewerApp.set_stage)
        stage_row = tk.Frame(self.frame, bg=_BG, padx=8)
        stage_row.pack(fill="x")
        tk.Label(stage_row, text="stage", font=("monospace", 10), fg=_FG_DIM,
                 bg=_BG).pack(side="left")
        self._stages = {st.name: st for st in load_stages()}
        self.stage_var = tk.StringVar(value=self.stage)
        stage_combo = ttk.Combobox(stage_row, textvariable=self.stage_var,
                                    values=list(self._stages), state="readonly", width=10)
        stage_combo.pack(side="left", padx=(4, 8))
        stage_combo.bind("<<ComboboxSelected>>", self._on_stage_selected)
        self._stage_note = tk.Label(stage_row, font=("monospace", 8), fg=_FG_DIM, bg=_BG,
                                     anchor="w", justify="left", wraplength=620)
        self._stage_note.pack(side="left", fill="x", expand=True)
        self._render_stage_note()
        tk.Button(top, text="Select all", command=lambda: self._set_all(True), bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(side="right", padx=4)
        tk.Button(top, text="Deselect all", command=lambda: self._set_all(False), bg="#2a2a34",
                  fg=_FG, activebackground="#3a3a48").pack(side="right")

        self._build_episode_filter_panel()

        # scrollable episode list - a plain Frame doesn't scroll on its own,
        # this is the standard Canvas+inner-Frame+Scrollbar pattern
        list_area = tk.Frame(self.frame, bg=_BG)
        list_area.pack(fill="both", expand=True, padx=8)
        list_canvas = tk.Canvas(list_area, bg=_BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(list_area, orient="vertical", command=list_canvas.yview)
        self._rows_frame = tk.Frame(list_canvas, bg=_BG)
        self._rows_frame.bind(
            "<Configure>", lambda _e: list_canvas.configure(scrollregion=list_canvas.bbox("all"))
        )
        list_canvas.create_window((0, 0), window=self._rows_frame, anchor="nw")
        list_canvas.configure(yscrollcommand=scrollbar.set)
        list_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        bind_mousewheel(list_canvas)

        # collapsible panels below the episode list (2026-08-24 UI report:
        # match the timeline screen's collapsible side-panel structure),
        # closed by default and remembering whichever open/closed state was
        # last left (`self._panel`) - an inner padded row on each keeps the
        # same padx/pady margin the old flat frames had.
        bottom = tk.Frame(self._panel("batch", "panel_open_batch"), bg=_BG, padx=8, pady=8)
        bottom.pack(fill="x")
        tk.Label(bottom, text="n", font=("monospace", 10), fg=_FG_DIM, bg=_BG).pack(side="left")
        self.n_var = tk.StringVar(value=str(self._prefs.get("n", "30")))
        tk.Entry(bottom, textvariable=self.n_var, width=6, bg="#1a1a22", fg=_FG,
                  insertbackground=_FG).pack(side="left", padx=(4, 12))
        # section mix: draw the batch to the course-plan section quotas
        # instead of uniformly over whatever episodes are ticked
        self.section_mix_var = tk.BooleanVar(value=bool(self._prefs.get("section_mix", True)))
        tk.Checkbutton(bottom, text="section mix", variable=self.section_mix_var,
                        font=("monospace", 9), fg=_FG_DIM, bg=_BG, activebackground=_BG,
                        activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                        bd=0).pack(side="left")
        self.mix_vars = {}
        for section, share in DEFAULT_SECTION_MIX.items():
            tk.Label(bottom, text=section[:5], font=("monospace", 8), fg=_FG_DIM,
                     bg=_BG).pack(side="left", padx=(6, 1))
            var = tk.StringVar(value=str(self._prefs.get("mix", {}).get(section,
                                                                   int(share * 100))))
            tk.Entry(bottom, textvariable=var, width=3, bg="#1a1a22", fg=_FG,
                     insertbackground=_FG).pack(side="left")
            self.mix_vars[section] = var
        tk.Label(bottom, text="%", font=("monospace", 8), fg=_FG_DIM,
                 bg=_BG).pack(side="left", padx=(1, 12))

        # target the holdout episodes INSTEAD of avoiding them - the only way
        # to build a validation set, and nothing is measurable without one
        # the class prompt is the slow half of labelling and the half that can
        # be filled in later from a filtered review - skipping it trades
        # occlusion/traversability coverage for detector boxes now
        self.skip_traverse_var = tk.BooleanVar(value=bool(self._prefs.get("skip_traverse", False)))
        tk.Checkbutton(bottom, text="skip class prompt (occlusion + traverse)",
                        variable=self.skip_traverse_var,
                        font=("monospace", 9), fg=_FG_DIM, bg=_BG, activebackground=_BG,
                        activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                        bd=0).pack(side="left", padx=(0, 12))

        # Deliberately NOT remembered. Every other field is a preference;
        # this one decides whether the frames you are about to label become
        # training data or the measuring stick. Silently inheriting it from a
        # session you no longer remember is how a val set gets polluted, and
        # that is unrecoverable - it invalidates every number measured after.
        # Cheap to re-tick, so it is re-ticked.
        self.val_var = tk.BooleanVar(value=False)
        tk.Checkbutton(bottom, text="validation frames only", variable=self.val_var,
                        font=("monospace", 9), fg=_WARN, bg=_BG, activebackground=_BG,
                        activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                        bd=0).pack(side="left", padx=(0, 12))
        tk.Button(bottom, text="Start random batch", command=self._start_random_batch,
                  bg="#204020", fg=_FG, activebackground="#2a5a2a").pack(side="left")
        # The other way to choose frames. The sampler answers "a
        # representative batch"; the targeting screen answers "the frames
        # matching THIS criterion, from THIS detector, over THIS course" -
        # which changed three times in one night, so it is a form rather
        # than a constant in a script (viewer/targeting_screen.py).
        tk.Button(bottom, text="Targeted selection...",
                  command=self._open_targeting, bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(6, 0))
        self.status_label = tk.Label(bottom, text="", font=("monospace", 9), fg=_FG_DIM, bg=_BG)
        self.status_label.pack(side="left", padx=12)

        # model-assisted labeling, configured from the stage rather than from
        # yet another panel: the stage's current detector is exactly the one
        # worth being assisted by, and anything else is a showcase question
        assist_panel = self._panel("label assist", "panel_open_assist")
        assist_row = tk.Frame(assist_panel, bg=_BG, padx=8, pady=4)
        assist_row.pack(fill="x")
        weights = default_model("yolo", self.stage)
        self.assist_var = tk.BooleanVar(
            value=weights.exists() and bool(self._prefs.get("assist", True)))
        tk.Checkbutton(assist_row,
                        text=f"label assist: {weights.name}"
                             + ("" if weights.exists() else "  (not trained yet)"),
                        variable=self.assist_var, font=("monospace", 9),
                        fg=_FG_DIM if weights.exists() else _FAIL, bg=_BG,
                        activebackground=_BG, activeforeground=_FG, selectcolor="#1a1a22",
                        highlightthickness=0, bd=0,
                        state="normal" if weights.exists() else "disabled").pack(side="left")
        # The culling the detector's own output goes through everywhere else
        # (mountnav.perception.coherence). On by default: a proposal queue is
        # where two boxes on one ring and two `current` rings cost the most -
        # every one of them is a keypress spent declining something that
        # should never have been offered.
        self.assist_cull_var = tk.BooleanVar(value=bool(self._prefs.get("assist_cull", True)))
        tk.Checkbutton(assist_row, text="cull", variable=self.assist_cull_var,
                        font=("monospace", 9), fg=_FG_DIM, bg=_BG, activebackground=_BG,
                        activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                        bd=0, state="normal" if weights.exists() else "disabled").pack(
            side="left", padx=(8, 0))
        tk.Label(assist_row, text="proposals only - 'a'/'d' accept one, "
                                   "nothing is saved unprompted",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG).pack(side="left", padx=8)

        # perception_v2's already-emitted detections, read from disk. Shown
        # here rather than offered as a toggle because there is nothing to
        # configure and nothing to pay: the rows exist for every observed
        # frame of every episode, so the only fact worth surfacing is WHICH
        # parameter set is being suggested from - two variants differ by the
        # selection rule, and labelling against the wrong one is invisible.
        v2_row = tk.Frame(assist_panel, bg=_BG, padx=8)
        v2_row.pack(fill="x", pady=(0, 4))
        _dir, v2_note = find_variant_dir(self.stage, self._v2_variant)
        tk.Label(v2_row, text=v2_note
                              + ("   'v' accepts a whole frame, 'b' rejects it"
                                 if _dir else "   (manual labelling only)"),
                 font=("monospace", 8), fg=_FG_DIM if _dir else _WARN, bg=_BG).pack(side="left")

        self._build_review_panel()

        self.refresh()
        self._update_review_count()

    def destroy(self) -> None:
        """Frame AND the Tcl variables behind it.

        `frame.destroy()` frees the widgets but not the `tk.Variable`s: each
        one registers a variable in the Tcl interpreter that only goes away
        when the Python object is garbage collected. Measured 2026-08-24, a
        screen swap leaked ~88 Tcl variables and ~51 commands, and layout time
        tracked the accumulation exactly - 1150 ms to 2164 ms over five swaps
        of identical content. That compounding is what made a long session
        unusable; restarting the app only helped because it discarded it."""
        release_variables(self)
        release_variables(self._checked)
        # `release_variables(self)` only reaches variables held *directly* on
        # the instance, so the filter panels' dicts have to be named too -
        # the course row alone is 28 of them per screen, which is the same
        # order as the per-swap leak measured above.
        for name in ("_ef_course", "_ef_section", "_ef_labels", "_rv_class",
                     "_rv_occl", "_rv_trav", "mix_vars"):
            release_variables(getattr(self, name, {}))
        self.frame.destroy()

    # -- collapsible panels, remembered per-panel across sessions --------------

    def _panel(self, title: str, key: str) -> tk.Frame:
        """`collapsible_panel`, closed by default (first-ever run) and
        thereafter opening/closing to whatever it was last left at - one
        `prefs` key per panel, so each panel's open/closed state is
        independent of the others'."""
        return collapsible_panel(
            self.frame, title, initial_open=bool(self._prefs.get(key, False)),
            on_toggle=lambda is_open, key=key: save_prefs({key: is_open}))

    # -- content --------------------------------------------------------------

    def refresh(self) -> None:
        import time as _time
        _t0 = _time.perf_counter()
        with step("picker: destroy old rows",
                  f"({count_widgets(self._rows_frame)} widgets)"):
            for child in self._rows_frame.winfo_children():
                child.destroy()
        self._toggles = {}
        with step("picker: discover_episodes"):
            self._episodes = discover_episodes(self.episodes_root, self.plan_path)
        # Cached for the lifetime of this refresh (and reused by
        # `_review_matches`/`_start_random_batch` until the next refresh) -
        # this screen never itself writes labels, only screens that replace
        # it do (`ViewerApp._swap` destroys the picker on navigation), so
        # one read per refresh is exactly as fresh as re-reading on every
        # keystroke/click would be, without the repeated disk I/O + JSON
        # parse on each one (2026-08-24 perf pass).
        with step("picker: load_labels"):
            self._labels_cache = load_labels(self.labels_path)
        labels = self._labels_cache
        with step("picker: resolve courses"):
            self._resolve_courses(labels)
        with step("picker: filter"):
            hidden = self._episode_filter_excluded(labels)

        # `_checked` (the random-batch/review inclusion state) is upserted
        # for every *discovered* episode regardless of what the filter panel
        # is showing - callers elsewhere (`_review_matches`,
        # `_start_random_batch`) index it by every episode in
        # `self._episodes`, so a filtered-out episode still needs an entry.
        for ep in self._episodes:
            var = self._checked.get(ep.path)
            if var is None:
                # trace attached ONCE, at creation. It used to be re-added on
                # every refresh to vars that persist across refreshes, so a
                # var ended up with N identical callbacks after N refreshes
                # (2026-08-24) - the write handler then ran N times per click.
                var = tk.BooleanVar(value=ep.path.name not in _EXCLUDED)
                var.trace_add("write", lambda *_a, name=ep.path.name, v=var:
                              (_EXCLUDED.discard(name) if v.get() else _EXCLUDED.add(name)))
                self._checked[ep.path] = var

        sections = self._episode_sections()
        rows = []  # (EpisodeInfo, n_labeled, section) - after the filter panel above
        for ep in self._episodes:
            if ep.path.name in hidden:
                continue
            rows.append((ep, label_count(labels, ep.path), sections.get(ep.path.name, "?")))

        # column widths auto-fit to what is actually shown (2026-08-24 UI
        # report: hardcoded widths either clip a long name or waste space
        # on a short one) - `max(..., default=0)` so an empty filtered list
        # still leaves room for the header text itself
        def _w(header_text: str, cells: list[str]) -> int:
            return max([len(header_text), *(len(c) for c in cells)])

        w_name = _w("episode", [ep.path.name for ep, _n, _s in rows])
        w_course = _w("course", [self._course(ep).display for ep, _n, _s in rows])
        w_src = _w("src", [self._course(ep).source for ep, _n, _s in rows])
        w_mount = _w("mount", [ep.mount for ep, _n, _s in rows])
        w_section = _w("section", [s for _e, _n, s in rows])
        w_labeled = _w("labeled", [f"{n}/{ep.n_frames}" for ep, n, _s in rows])
        w_kind = _w("kind", [ep.badge for ep, _n, _s in rows])

        header = tk.Frame(self._rows_frame, bg=_BG)
        header.pack(fill="x", pady=(0, 4))
        for text, width in [("", 3), ("episode", w_name), ("course", w_course),
                             ("src", w_src), ("mount", w_mount), ("section", w_section),
                             ("kind", w_kind), ("labeled", w_labeled), ("", 10)]:
            tk.Label(header, text=text, font=("monospace", 9, "bold"), fg=_FG_DIM, bg=_BG,
                     width=width, anchor="w").pack(side="left")

        _t_rows = _time.perf_counter()
        for ep, n_labeled, section in rows:
            var = self._checked[ep.path]

            row = tk.Frame(self._rows_frame, bg=_BG)
            row.pack(fill="x")
            toggle = _CheckToggle(row, var)
            toggle.pack(side="left", padx=(2, 6))
            self._toggles[ep.path] = toggle
            tk.Label(row, text=ep.path.name, font=("monospace", 9), fg=_FG, bg=_BG,
                     width=w_name, anchor="w").pack(side="left")
            # a guessed course must not read as a curated one: `~` in the
            # name AND dimmed AND its source spelled out in its own column
            course = self._course(ep)
            tk.Label(row, text=course.display, font=("monospace", 9),
                     fg=_FG if course.source == PLAN else _FG_DIM, bg=_BG,
                     width=w_course, anchor="w").pack(side="left")
            tk.Label(row, text=course.source, font=("monospace", 9),
                     fg=_FG_DIM if course.source == PLAN else _WARN, bg=_BG,
                     width=w_src, anchor="w").pack(side="left")
            tk.Label(row, text=ep.mount, font=("monospace", 9), fg=_FG, bg=_BG,
                     width=w_mount, anchor="w").pack(side="left")
            tk.Label(row, text=section, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                     width=w_section, anchor="w").pack(side="left")
            # `compacted` in particular has to be visible: a compacted eval
            # flight has lost the pixels of its policy-driven frames, so what
            # you can still ask of it is different (2026-08-24).
            tk.Label(row, text=ep.badge, font=("monospace", 9),
                     fg=_WARN if ep.compacted else _FG_DIM, bg=_BG,
                     width=w_kind, anchor="w").pack(side="left")
            tk.Label(row, text=f"{n_labeled}/{ep.n_frames}", font=("monospace", 9),
                     fg=_ACCENT if n_labeled else _FG_DIM, bg=_BG, width=w_labeled,
                     anchor="w").pack(side="left")
            tk.Button(row, text="Open timeline",
                      command=lambda p=ep.path: self._on_open_timeline(
                          p, self.timeline_review_var.get()),
                      bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")

        # The layout pass, not widget creation, is where the time goes:
        # measured 2026-08-24, creating 487 widgets costs ~10ms while
        # realizing them costs 10-22s (Tk over XWayland, ~20-45ms per widget
        # of X round-trip). Forcing it here rather than letting it happen
        # invisibly on the next event loop turn is what makes that
        # attributable instead of "the app feels slow".
        #
        # That is the ONLY thing this pass buys, so it is skipped when the
        # instrumentation is off (`MOUNTNAV_TIMING=0`): the real app lays the
        # same widgets out on its next event-loop turn either way, and the
        # test suite - which withdraws every root and maps no window - then
        # never pays for realizing widgets nobody looks at. Measured
        # 2026-08-27: 3.3 s per PickerScreen construct+destroy with the
        # forced pass, 14 ms without.
        if timing_enabled():
            _n = count_widgets(self._rows_frame)
            _build_ms = 1000 * (_time.perf_counter() - _t_rows)
            _t_lay = _time.perf_counter()
            self._rows_frame.update_idletasks()
            _lay_ms = 1000 * (_time.perf_counter() - _t_lay)
            log(f"picker: {len(rows)} rows / {_n} widgets | build {_build_ms:.0f} ms"
                f" | LAYOUT {_lay_ms:.0f} ms ({_lay_ms/max(_n,1):.1f} ms/widget)"
                f" | refresh total {1000*(_time.perf_counter()-_t0):.0f} ms"
                + ("   <-- Tk realization, see docs/deprecated/sessions/UI_PERFORMANCE.md"
                   if _lay_ms > 1000 else ""))

        # drop checkbox state for episodes that no longer exist (stale key) -
        # compared against every *discovered* episode, not the currently
        # visible subset, so a ticked episode's inclusion survives toggling
        # the filter on and off again (`_episode_filter_excluded` above is
        # what actually keeps a hidden episode out of a batch/review while
        # the filter is on, not dropping it from `_checked` here)
        self._checked = {p: v for p, v in self._checked.items()
                          if p in {ep.path for ep in self._episodes}}
        chosen_courses = [k for k, v in self._ef_course.items() if v.get()]
        self.status_label.configure(
            text=f"{len(rows)}/{len(self._episodes)} episode(s) shown"
                 + (f", course {'+'.join(chosen_courses[:3])}"
                    + (f" +{len(chosen_courses) - 3}" if len(chosen_courses) > 3 else "")
                    if chosen_courses else ""))

    # -- filter the episode list -------------------------------------------------

    def _build_episode_filter_panel(self) -> None:
        # the title names the axes so a closed panel still advertises them -
        # a course filter nobody finds is a coverage gap nobody closes
        panel = tk.Frame(self._panel("episode filters - section / labels / course",
                                      "panel_open_epfilter"), bg=_BG, padx=8, pady=4)
        panel.pack(fill="x")
        tk.Label(panel, text="(all unchecked = no filter on that row)",
                 font=("monospace", 9, "bold"), fg=_FG_DIM, bg=_BG, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w")

        ef = self._prefs.get("episode_filter", {})
        # "?" alongside the real course-plan sections: some discovered
        # episodes (live-control recordings, mostly) have no course-plan
        # entry at all - an explicit value keeps them findable/filterable
        # instead of silently unreachable, same as UNSET_OCCLUSION etc. do
        # for the review panel below.
        sections = (*sorted(set(self._episode_sections().values())), "?")
        self._ef_section = self._check_group(
            panel, "section", sections, 1, self._on_episode_filter_change,
            initial=frozenset(ef.get("section", ())))
        self._ef_labels = self._check_group(
            panel, "labels", ("labeled", "unlabeled"), 2, self._on_episode_filter_change,
            initial=frozenset(ef.get("labels", ())))

        # The course row is built by `refresh()` instead of here: which
        # courses exist is only known after the episodes have been discovered
        # and grouped. Header, buttons and warning line are static, so they
        # are built once and only the checkboxes are repopulated.
        tk.Label(panel, text="course", font=("monospace", 8), fg=_FG_DIM, bg=_BG,
                 width=6, anchor="w").grid(row=3, column=0, sticky="nw")
        course_holder = tk.Frame(panel, bg=_BG)
        course_holder.grid(row=3, column=1, sticky="w")
        buttons = tk.Frame(course_holder, bg=_BG)
        buttons.pack(fill="x", anchor="w")
        tk.Button(buttons, text="all", command=lambda: self._set_all_courses(True),
                  font=("monospace", 8), bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left")
        tk.Button(buttons, text="none", command=lambda: self._set_all_courses(False),
                  font=("monospace", 8), bg="#2a2a34", fg=_FG,
                  activebackground="#3a3a48").pack(side="left", padx=(4, 8))
        # `~name` is a course grouped from the trajectory, not one named in
        # the plan - and the counts are the point of the row: a course with 0
        # labels is where the next batch should come from.
        tk.Label(buttons, text="~name = grouped by trajectory, not in course_plan.json"
                                "   ·   least-labelled first   ·   (Nep, Nlbl)",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG).pack(side="left")
        self._course_boxes = tk.Frame(course_holder, bg=_BG)
        self._course_boxes.pack(fill="x", anchor="w")
        self._course_note = tk.Label(panel, font=("monospace", 8), fg=_FG_DIM, bg=_BG,
                                      anchor="w", justify="left", wraplength=900)
        self._course_note.grid(row=4, column=1, sticky="w")

    # -- course identity, one resolution shared by all three consumers ---------

    def _course(self, ep) -> CourseId:
        return self._course_of.get(ep.path.name, CourseId(UNKNOWN_COURSE, NO_SOURCE))

    def _resolve_courses(self, labels: list[dict]) -> None:
        """Resolve every discovered episode's course, then rebuild the filter
        row from the result.

        The centroid pass is skipped entirely when the plan already names
        every episode - it is memoised per process (`courses.centroids`) and
        cheap when warm (98 episodes / 89.3 MB of `ticks.jsonl` in 0.11 s,
        measured 2026-08-26), but "cheap" is not "free" and a plan-complete
        corpus has nothing to infer."""
        names = [ep.path.name for ep in self._episodes]
        plan = self._plan_courses = plan_courses(self.plan_path)
        needs_centroids = any(name not in plan for name in names)
        courses = (group_courses(centroids(self.episodes_root))
                   if names and needs_centroids else [])
        self._course_of = resolve_courses(names, plan, courses)
        self._course_rows = course_rows(self._course_of, labels)
        self._render_course_filter()

    def _render_course_filter(self) -> None:
        """One checkbox per course, least-labelled first, in a wrapped grid -
        26 courses do not fit on one line the way `section` does."""
        if not hasattr(self, "_course_boxes"):
            return
        for child in self._course_boxes.winfo_children():
            child.destroy()
        selected = frozenset(self._prefs.get("episode_filter", {}).get("course", ()))
        columns = 3
        for i, row in enumerate(self._course_rows):
            var = self._ef_course.get(row.name)
            if var is None:
                var = tk.BooleanVar(value=row.name in selected)
                self._ef_course[row.name] = var
            marker = "" if row.source == PLAN else "~"
            tk.Checkbutton(
                self._course_boxes,
                text=f"{marker}{row.name} ({len(row.episodes)}ep, {row.n_labels}lbl)",
                variable=var, command=self._on_episode_filter_change,
                font=("monospace", 8), fg=_WARN if not row.n_labels else _FG_DIM,
                bg=_BG, activebackground=_BG, activeforeground=_FG,
                selectcolor="#1a1a22", highlightthickness=0, bd=0, anchor="w"
            ).grid(row=i // columns, column=i % columns, sticky="w")
        # drop vars for courses that no longer exist, so a stale name cannot
        # keep filtering invisibly
        live = {row.name for row in self._course_rows}
        self._ef_course = {k: v for k, v in self._ef_course.items() if k in live}
        self._render_course_note()

    def _render_course_note(self) -> None:
        """Two facts worth saying out loud under the row: how much of the
        corpus is only guessed at, and any pair of course names close enough
        to be one course typed twice.

        The duplicate is reported, never merged - collapsing
        `vakthros_ascent` into `valkthros_ascent` would move one course's
        labels onto another's count, which is the exact question this filter
        exists to answer. Whether they are the same course is a decision for
        `data/course_plan.json`, not for a listing.

        Checked over the PLAN's own course names, not over the row names: a
        cluster the plan names nothing in falls back to an episode name
        (`run12`), and episode names are all within one edit of each other,
        so every pair would be reported as a typo of every other. The
        curated namespace is the only one where near-identical means
        suspicious."""
        derived = sum(r.n_derived for r in self._course_rows)
        total = sum(len(r.episodes) for r in self._course_rows)
        empty = [r.name for r in self._course_rows if not r.n_labels]
        dupes = near_duplicate_names(getattr(self, "_plan_courses", {}).values())
        bits = [f"{len(self._course_rows)} courses over {total} episodes"
                + (f", {derived} grouped by trajectory (~)" if derived else "")]
        if empty:
            bits.append("ZERO labels: " + ", ".join(empty[:6])
                        + (f" (+{len(empty) - 6})" if len(empty) > 6 else ""))
        for a, b in dupes:
            bits.append(f"'{a}' and '{b}' differ by one typo - same course? "
                        f"fix it in data/course_plan.json, not here")
        self._course_note.configure(text="   ·   ".join(bits),
                                     fg=_WARN if (empty or dupes) else _FG_DIM)

    def _set_all_courses(self, value: bool) -> None:
        for var in self._ef_course.values():
            var.set(value)
        self._on_episode_filter_change()

    def _on_episode_filter_change(self) -> None:
        """Live-filters as you tick, and remembers the setting immediately -
        there is no separate submit action for a view filter to checkpoint
        on, unlike the batch/review forms below."""
        chosen = {"section": [k for k, v in self._ef_section.items() if v.get()],
                  "labels": [k for k, v in self._ef_labels.items() if v.get()],
                  "course": [k for k, v in self._ef_course.items() if v.get()]}
        save_prefs({"episode_filter": chosen})
        # `_prefs` is the snapshot every panel restores from, and
        # `_render_course_filter` reads the course selection out of it when
        # it creates a var for a course seen for the first time - so it has
        # to move with the file, not lag a session behind it.
        self._prefs["episode_filter"] = chosen
        self.refresh()

    def _episode_filter_excluded(self, labels: list[dict]) -> set[str]:
        """Names of episodes the filter panel above is currently hiding -
        empty when nothing is ticked (no filter). Shared by `refresh()` (so
        the row list and the actual predicate can't drift apart) and by
        `_start_random_batch`/`_review_matches` (2026-08-24: "if filtering
        is on, only select from visible episodes") - a hidden episode is
        excluded from both, on top of whatever the per-row checkboxes
        already exclude.

        The course constraint (2026-08-26) is applied here, in the one place
        all three consumers already funnel through, rather than in each of
        them: a course filter the episode list and the sampler could disagree
        about would draw a batch from episodes the screen is not showing."""
        checked_sections = {k for k, v in self._ef_section.items() if v.get()}
        checked_presence = {k for k, v in self._ef_labels.items() if v.get()}
        checked_courses = {k for k, v in self._ef_course.items() if v.get()}
        if not checked_sections and not checked_presence and not checked_courses:
            return set()
        sections = self._episode_sections()
        out = set()
        for ep in self._episodes:
            section = sections.get(ep.path.name, "?")
            if checked_sections and section not in checked_sections:
                out.add(ep.path.name)
                continue
            if checked_courses and self._course(ep).name not in checked_courses:
                out.add(ep.path.name)
                continue
            if checked_presence:
                has_labels = label_count(labels, ep.path) > 0
                wants = (("labeled" in checked_presence and has_labels)
                        or ("unlabeled" in checked_presence and not has_labels))
                if not wants:
                    out.add(ep.path.name)
        return out

    # -- review existing labels ------------------------------------------------

    def _check_group(self, parent, title: str, values, row: int,
                     on_change: Callable[[], None],
                     initial: frozenset[str] = frozenset()) -> dict:
        """A labelled row of checkboxes -> {value: BooleanVar}. All-unchecked
        means "no constraint on this field", matching `LabelFilter`.
        `initial` pre-checks whichever values were checked last session;
        `on_change` fires on every click (shared by the episode-filter panel
        above and the review-labels panel below, each with its own callback)."""
        tk.Label(parent, text=title, font=("monospace", 8), fg=_FG_DIM, bg=_BG,
                 width=6, anchor="w").grid(row=row, column=0, sticky="w")
        holder = tk.Frame(parent, bg=_BG)
        holder.grid(row=row, column=1, sticky="w")
        vars_: dict = {}
        for value in values:
            var = tk.BooleanVar(value=value in initial)
            tk.Checkbutton(holder, text=value, variable=var, command=on_change,
                            font=("monospace", 8), fg=_FG_DIM, bg=_BG, activebackground=_BG,
                            activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                            bd=0).pack(side="left")
            vars_[value] = var
        return vars_

    def _build_review_panel(self) -> None:
        panel = tk.Frame(self._panel("review labels", "panel_open_review"), bg=_BG, padx=8,
                         pady=4)
        panel.pack(fill="x")
        tk.Label(panel, text="(all unchecked = no filter on that row)",
                 font=("monospace", 9, "bold"), fg=_FG_DIM, bg=_BG, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="w")
        # restored from the last session's `_remember()`, same as the batch
        # panel's fields above - a filter typed once shouldn't need retyping
        # every time the picker reopens
        rv = self._prefs.get("review", {})
        self._rv_class = self._check_group(
            panel, "class", (CURRENT, NEXT, NONE_CLASS, SKIP_CLASS), 1,
            self._update_review_count, initial=frozenset(rv.get("class", ())))
        self._rv_occl = self._check_group(
            panel, "occl", (*OCCLUSIONS, UNSET_OCCLUSION), 2,
            self._update_review_count, initial=frozenset(rv.get("occl", ())))
        self._rv_trav = self._check_group(
            panel, "trav", (*TRAVERSABILITY, UNSET_TRAVERSE), 3,
            self._update_review_count, initial=frozenset(rv.get("trav", ())))

        row = tk.Frame(panel, bg=_BG)
        row.grid(row=4, column=1, sticky="w", pady=(2, 0))
        tk.Label(row, text="edge", font=("monospace", 8), fg=_FG_DIM, bg=_BG).pack(side="left")
        self._rv_edge = tk.StringVar(value=rv.get("edge", "any"))
        ttk.Combobox(row, textvariable=self._rv_edge, values=["any", "near", "far"],
                     state="readonly", width=5).pack(side="left", padx=(2, 8))
        self._rv_edge.trace_add("write", lambda *_a: self._update_review_count())
        tk.Label(row, text="episode~", font=("monospace", 8), fg=_FG_DIM, bg=_BG).pack(side="left")
        self._rv_episode = tk.StringVar(value=rv.get("episode", ""))
        tk.Entry(row, textvariable=self._rv_episode, width=8, bg="#1a1a22", fg=_FG,
                 insertbackground=_FG).pack(side="left", padx=(2, 8))
        self._rv_episode.trace_add("write", lambda *_a: self._update_review_count())
        self._rv_button = tk.Button(row, text="Review", command=self._start_review,
                                     bg="#2a2a34", fg=_FG, activebackground="#3a3a48")
        self._rv_button.pack(side="left")
        self._rv_count = tk.Label(row, text="", font=("monospace", 8), fg=_FG_DIM, bg=_BG)
        self._rv_count.pack(side="left", padx=8)

        # Read-only, scoped to whichever episodes are ticked above - "Review"
        # walks the pooled matches with no editing, space/-> to advance
        # (label_review_screen.py). Distinct from the checkbox below, which
        # instead restricts the full timeline screen to labeled frames only.
        tk.Label(panel, text="(Review walks only the episodes ticked above, read-only)",
                 font=("monospace", 8), fg=_FG_DIM, bg=_BG, anchor="w").grid(
            row=5, column=1, sticky="w")

        # "Open timeline" review mode - ticking this restricts every
        # subsequent "Open timeline" click to a read-only walk of just that
        # episode's labeled frames, instead of the full episode with
        # editing enabled (TimelineScreen's `review_only`).
        tl_row = tk.Frame(panel, bg=_BG)
        tl_row.grid(row=6, column=0, columnspan=2, sticky="w", pady=(4, 0))
        self.timeline_review_var = tk.BooleanVar(value=bool(rv.get("timeline_review", False)))
        tk.Checkbutton(tl_row, text="Open timeline in review mode (labeled frames only, "
                                     "read-only, space walks them)",
                        variable=self.timeline_review_var,
                        font=("monospace", 9), fg=_FG_DIM, bg=_BG, activebackground=_BG,
                        activeforeground=_FG, selectcolor="#1a1a22", highlightthickness=0,
                        bd=0).pack(side="left")

    def _review_filter(self) -> LabelFilter:
        chosen = lambda group: frozenset(k for k, v in group.items() if v.get())  # noqa: E731
        return LabelFilter(classes=chosen(self._rv_class), occlusions=chosen(self._rv_occl),
                           traversabilities=chosen(self._rv_trav),
                           episode_contains=self._rv_episode.get().strip(),
                           edge=self._rv_edge.get())

    def _review_matches(self) -> list:
        # `self._labels_cache` (set by `refresh()`) rather than re-reading
        # the label file here - this method fires on every keystroke in the
        # episode~ box, and re-reading + re-parsing the whole label file
        # per keystroke was measurable typing lag (2026-08-24 perf pass);
        # the file can't have changed underneath a live PickerScreen anyway
        # (nothing on this screen writes labels, and the screens that do
        # replace it - `ViewerApp._swap` destroys the picker on navigation).
        labels = self._labels_cache
        matches = matching_frames(labels, self._review_filter(), self._episode_sections())
        # scoped to whichever episodes are ticked in the list above, AND
        # (2026-08-24) whichever the episode-filter panel is currently
        # hiding - "selected files" means both constraints together, same
        # exclusion set `_start_random_batch` builds
        excluded = {ep.path.name for ep in self._episodes if not self._checked[ep.path].get()}
        excluded |= self._episode_filter_excluded(labels)
        return [m for m in matches if m[0].name not in excluded]

    def _update_review_count(self, *_args) -> None:
        try:
            n = len(self._review_matches())
        except (OSError, ValueError, KeyError) as exc:  # missing/malformed manifest, bad filter
            self._rv_count.configure(text=str(exc)[:40], fg=_FAIL)
            return
        self._rv_count.configure(text=f"{n} frames match", fg=_FG_DIM)

    def _start_review(self) -> None:
        try:
            matches = self._review_matches()
        except (OSError, ValueError, KeyError) as exc:  # same as _update_review_count's guard -
            # unguarded here before, this crashed the click instead of
            # showing anything (2026-08-24: reported live as "button
            # doesn't work" for a different but same-shaped bug)
            self._rv_count.configure(text=str(exc)[:40], fg=_FAIL)
            return
        if not matches:
            self._rv_count.configure(text="nothing matches that filter/selection", fg=_FAIL)
            return
        self._remember()
        self._on_start_label_review(matches, self.labels_path, "review")

    def _remember(self) -> None:
        """Store the form as it was actually used - on batch start (or
        Review), not on every keystroke, so a half-typed value never becomes
        the default. Called from both `_start_random_batch` and
        `_start_review`, so either action checkpoints the whole form,
        review filters included - not just whichever one was actually
        clicked.

        `val_var` ("validation frames only") is deliberately excluded - see
        its own comment where it's built: silently inheriting it from a
        session you no longer remember is how a validation set gets
        polluted, so it is cheap to re-tick and never remembered."""
        save_prefs({
            "n": self.n_var.get(),
            "section_mix": bool(self.section_mix_var.get()),
            "mix": {s: v.get() for s, v in self.mix_vars.items()},
            "skip_traverse": bool(self.skip_traverse_var.get()),
            "assist": bool(self.assist_var.get()),
            "assist_cull": bool(self.assist_cull_var.get()),
            "review": {
                "class": [k for k, v in self._rv_class.items() if v.get()],
                "occl": [k for k, v in self._rv_occl.items() if v.get()],
                "trav": [k for k, v in self._rv_trav.items() if v.get()],
                "edge": self._rv_edge.get(),
                "episode": self._rv_episode.get(),
                "timeline_review": bool(self.timeline_review_var.get()),
            },
        })

    def _assist_config(self) -> dict | None:
        """Detector config for label assist, or None when off/untrained."""
        weights = default_model("yolo", self.stage)
        if not self.assist_var.get() or not weights.exists():
            return None
        # `build_detector` ignores keys it does not know, so the selector
        # rides along in the same dict rather than needing its own parameter
        # through every screen between here and the proposal queue
        return {"kind": "yolo", "weights_path": weights, "conf_threshold": 0.25,
                "coherence_select": "area" if self.assist_cull_var.get() else ""}

    def _render_stage_note(self) -> None:
        st = self._stages.get(self.stage_var.get())
        if st is None:
            self._stage_note.configure(text="")
            return
        warn = "  [archived - do not add labels]" if st.status == "archived" else ""
        self._stage_note.configure(text=f"{self.labels_path}{warn}",
                                    fg="#e0a040" if st.status == "archived" else _FG_DIM)

    def _open_targeting(self) -> None:
        """No silent no-op: a button with nothing wired behind it says so."""
        if self._on_targeting_missing():
            return
        self._remember()
        self._on_open_targeting()

    def _on_targeting_missing(self) -> bool:
        if self._on_open_targeting is None:
            self.status_label.configure(
                text="targeted selection is not available in this window", fg=_FAIL)
            return True
        return False

    def _on_stage_selected(self, _event=None) -> None:
        if self._on_stage_change is not None:
            self._on_stage_change(self.stage_var.get())

    def _set_all(self, value: bool) -> None:
        for var in self._checked.values():
            var.set(value)
        for toggle in self._toggles.values():
            toggle.render()

    def _mix(self) -> dict[str, float] | None:
        """Section shares from the UI, normalized to sum to 1. None when the
        entries do not parse or sum to zero."""
        try:
            raw = {s: float(v.get()) for s, v in self.mix_vars.items()}
        except ValueError:
            return None
        total = sum(raw.values())
        return None if total <= 0 else {s: v / total for s, v in raw.items() if v > 0}

    def _start_random_batch(self) -> None:
        try:
            n = int(self.n_var.get())
        except ValueError:
            self.status_label.configure(text="n must be an integer", fg=_FAIL)
            return
        if not any(v.get() for v in self._checked.values()):
            self.status_label.configure(text="no episodes selected", fg=_FAIL)
            return
        labels = self._labels_cache  # set by refresh() - see _review_matches's comment
        holdout = set(self._stages[self.stage_var.get()].holdout) \
            if self.stage_var.get() in self._stages else set()
        val_only = self.val_var.get()
        # (2026-08-24) "if filtering is on, only select from visible
        # episodes" - on top of whatever the per-row checkboxes exclude
        excluded = {ep.path.name for ep in self._episodes
                    if not self._checked[ep.path].get()}
        excluded |= self._episode_filter_excluded(labels)

        if self.section_mix_var.get():
            sections = self._episode_sections()
            if not sections:
                self.status_label.configure(text="data/course_plan.json missing - "
                                                 "untick 'section mix' to sample uniformly",
                                            fg=_FAIL)
                return
            mix = self._mix()
            if mix is None:
                self.status_label.configure(text="section percentages must be numbers "
                                                 "summing above zero", fg=_FAIL)
                return
            sampled = plan_batch(self._episodes, labels, sections, n, mix=mix,
                                 holdout=holdout, holdout_only=val_only, exclude=excluded)
            note = " / ".join(f"{c} {sec}" for sec, c in self._section_counts(sampled, sections))
            note += ("   VALIDATION SET (holdout only)" if val_only
                     else f"   (holdout excluded: {', '.join(sorted(holdout))})" if holdout
                     else "")
        else:
            selected = [ep for ep in self._episodes
                        if ep.path.name not in excluded
                        and (ep.path.name in holdout) == val_only]
            sampled = sample_pool(build_pool(selected, labels), n)
            note = "uniform" + ("   VALIDATION SET" if val_only else "")
        if not sampled:
            self.status_label.configure(
                text="nothing left to label - check the episode ticks, the course "
                     "filter, the section percentages and the validation toggle",
                fg=_FAIL)
            return
        self._remember()
        self.status_label.configure(text=f"{len(sampled)} frames: {note}",
                                    fg=_WARN if val_only else _FG_DIM)
        self._on_start_random_batch(sampled, self.labels_path,
                                    "validation labeling" if val_only else "labeling",
                                    self._assist_config(),
                                    not self.skip_traverse_var.get())

    def _episode_sections(self) -> dict[str, str]:
        """`run_hint -> section` from the plan this screen was pointed at -
        `self.plan_path`, the same file the course resolution reads, rather
        than a second hardcoded relative path that could name a different
        file (it did: this defaulted cwd-relative while
        `discover_episodes` used the repo-root-anchored one)."""
        if not self.plan_path.exists():
            return {}
        return episode_sections(json.loads(self.plan_path.read_text()))

    @staticmethod
    def _section_counts(sampled, sections) -> list[tuple[str, int]]:
        counts: dict[str, int] = {}
        for path, _idx in sampled:
            sec = sections.get(Path(path).name, "?")
            counts[sec] = counts.get(sec, 0) + 1
        return sorted(counts.items(), key=lambda kv: -kv[1])
