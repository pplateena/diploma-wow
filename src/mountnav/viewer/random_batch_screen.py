"""Random-batch labeling screen - sequential stepping through a pre-sampled
pool of (episode, frame_idx) pairs. The primary tool for building a stage's
label set; the rules it enforces are written up in docs/LABELING.md.

Two-class labeling (2026-08-23): **LMB draws a `current` box, RMB draws a
`next` box**, two opposite corners each. The class comes from the gesture,
so there is no mode to remember and no way to be "in the wrong class"
without seeing it - the in-flight box is tinted by class while you drag.

Every finished box goes through the modal `ClassPrompt` (occlusion, and
traversability for `current`), so a box can never land unclassified.

**Frames no longer auto-advance after one box.** They can't: a frame may
carry both a `current` and a `next`, and advancing on the first box would
make the second unreachable without an order-dependent rule to remember.
Advance is explicit (`space`/`->`; not Enter, which the class prompt owns)
and *refuses* on a frame with no
record at all, so a 200-frame batch cannot quietly come back with 180.

Each episode's frames are memmapped lazily and cached per screen instance,
not preloaded for the whole pool - only frames the pool actually visits get
opened.

**perception_v2 suggestions (2026-08-26).** The cheap source: the
`Detection` perception_v2 already emitted for every observed frame
(`viewer.suggestions`), a dict lookup rather than an inference, so a
proposal is on screen the moment the frame is and the GPU is never touched.

It feeds the **same review queue** a live detector's proposals do, and is
decided by the same keys - `a` accept, `f` accept with the class flipped
(the box stays exactly where it is), `d` decline, `x`/`b` dismiss the rest,
`v` accept the rest. One queue, not two: both sources produce "a box a
machine proposed, awaiting a verdict", and a second parallel implementation
of that is how the two would drift apart (2026-08-26 rework - the first
version drew every class at once with its own bulk accept/reject).

**One proposal on screen at a time.** A frame where v2 proposed both
`current` and `next` is two sequential decisions, never two dashed boxes
competing for the same keypress; committed labels are hidden while a
decision is pending, so what a key applies to is never ambiguous.

**Drawing your own box declines the proposal - after the box lands.** LMB
or RMB while a proposal is up means "I am answering this myself", but the
overlay is deliberately NOT swapped on the first corner click: the second
click is aimed relative to what is on screen, and moving the reference
mid-drag is disorienting. The decline is applied in `_save_box`, once the
box has actually been committed, and the next proposal appears then.

Accepting always routes the box through the ordinary `ClassPrompt` when the
prompt is enabled - the geometry is what a detector can answer, occlusion
and traversability are what it cannot.
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from typing import Callable

from mountnav.recorder.writer import has_frame, read_episode
from mountnav.schemas import Frame
from mountnav.viewer.boxes_geom import clamp_box, is_degenerate
from mountnav.viewer.canvas import FrameCanvas, to_uv
from mountnav.viewer.class_prompt import ClassPrompt
from mountnav.perception.coherence import CoherenceConfig
from mountnav.viewer.detector_config import build_detector
from mountnav.viewer.label_colors import (
    CLASS_COLORS, DETECTOR_CLASS_ALIASES, box_overlay, short_class,
    suggestion_overlay,
)
from mountnav.viewer.suggestions import SuggestionSource, pending_suggestions
from mountnav.viewer.rich_detections import (
    YOLO_DISPLAY_FLOOR, YoloBox, coherent_display)
from mountnav.viewer.labels_io import (
    CURRENT, NEXT, add_box, boxes_of, has_label, is_skipped, load_labels, pop_last_box,
    remove_label, set_label, skip_frame,
)

_BG = "#101014"
_FG = "#d8d8e0"
_FG_DIM = "#7a7a88"
_WARN = "#e0a040"


def _suggestion_box(s) -> YoloBox:
    """A cached v2 `Suggestion` as a `YoloBox`, so it enters the same review
    queue a live detector's proposal does and is decided by the same keys."""
    u = (s.bbox[0] + s.bbox[2]) / 2
    v = (s.bbox[1] + s.bbox[3]) / 2
    return YoloBox(u=u, v=v, conf=s.confidence,
                   w_norm=abs(s.bbox[2] - s.bbox[0]),
                   h_norm=abs(s.bbox[3] - s.bbox[1]), cls=f"ring_{s.cls}")


def _box_corners(box: YoloBox) -> list[float]:
    return [box.u - box.w_norm / 2, box.v - box.h_norm / 2,
            box.u + box.w_norm / 2, box.v + box.h_norm / 2]


def _box_class(box: YoloBox) -> str:
    return DETECTOR_CLASS_ALIASES.get(box.cls, CURRENT)


class RandomBatchScreen:
    def __init__(self, parent, samples: list[tuple[Path, int]], labels_path: Path,
                 on_back: Callable[[], None], title: str = "labeling",
                 assist_config: dict | None = None,
                 assist_floor: float = YOLO_DISPLAY_FLOOR,
                 ask_classes: bool = True,
                 suggest_source: SuggestionSource | None = None,
                 states: dict[tuple[str, int], str] | None = None) -> None:
        self.samples = samples
        self.title = title
        # perception_v2's cached Detection for the displayed frame, offered
        # as pre-drawn boxes. No detector, no GPU - see viewer/suggestions.py.
        self._suggest_source = suggest_source
        # why there is nothing to act on, so `v` can say it instead of
        # appearing broken; and the one-line notice `_render` appends
        self._suggest_reason = ""
        self._notice = ""
        # frames dismissed with `b`/`x` this session, so a rejected set stays
        # rejected while the frame is revisited (undo, a second box)
        self._suggest_dismissed: set[tuple[str, int]] = set()
        # the frame `_queue` was armed for, so arming happens once per frame
        # rather than on every render - a render happens after every saved
        # box, and re-arming there would resurrect a just-decided suggestion
        self._suggest_frame: tuple[Path, int] | None = None
        # Drawing by hand over a live suggestion declines it - but only once
        # the box is FINISHED. Swapping the overlay on the first click would
        # move the reference mid-drag, which is what this flag defers.
        self._decline_after_draw = False
        # `v` accepts a whole frame at once, but the class prompt is modal
        # and takes one box at a time - the rest wait here.
        self._accept_queue: list[tuple[list[float], str]] = []
        # (episode, frame_idx) -> "new"/"labelled"/"skipped" as of when the
        # session started, for a targeted list that may already be part-done
        # (viewer/frame_list.py). Absent for a random batch, which by
        # construction contains only unlabelled frames.
        self._states = states or {}
        # model-assisted labeling: proposals are drawn, never saved. `a`/`d`
        # accept one, and it then goes through the ordinary class prompt - so
        # nothing enters the label file that was not explicitly accepted and
        # classified by hand.
        self._assist_config = assist_config
        # "" / absent = off. The picker's `cull` checkbox writes this into the
        # same config dict the detector is built from.
        self._assist_cull = (assist_config or {}).get("coherence_select", "")
        self._assist_floor = assist_floor
        self._ask_classes = ask_classes
        self._assist = None
        self._assist_boxes: list[YoloBox] = []
        # Proposals are reviewed ONE AT A TIME, in isolation: while a decision
        # is pending, only that proposal is drawn - no ground truth, no other
        # proposals. Showing everything at once made "which one am I deciding
        # about" unanswerable, and an accepted proposal stayed on screen next
        # to the box it had just become.
        self._queue: list[YoloBox] = []
        #: which source filled `_queue` - "v2" (cached detections, the
        #: primary path) or "assist" (a live detector). ONE queue, not two:
        #: both are "a box a machine proposed, awaiting a/f/d", and a second
        #: parallel implementation of that is how the two would drift.
        self._queue_source = ""
        self._queue_total = 0          # for the "proposal 2/3" counter
        self._reviewing = False
        self._assist_frame: tuple[Path, int] | None = None
        self._assist_seq = 0
        self._q: queue.Queue = queue.Queue()
        self._poll_job = None
        self.labels_path = labels_path
        self.idx = 0
        self._episode_cache: dict[Path, tuple] = {}
        self._session_frames: list[tuple[str, int]] = []  # this screen's own undo history
        # the box currently being classified - drawn while the prompt is open
        # so the classes are chosen while looking at what they describe
        self._pending_box: dict | None = None

        self.frame = tk.Frame(parent, bg=_BG)
        top = tk.Frame(self.frame, bg=_BG, padx=8, pady=6)
        top.pack(fill="x")
        tk.Button(top, text="< Back", command=on_back,
                  bg="#2a2a34", fg=_FG, activebackground="#3a3a48").pack(side="left")
        self.header = tk.Label(top, font=("monospace", 10), fg=_FG_DIM, bg=_BG)
        self.header.pack(side="left", padx=12)

        self.canvas = FrameCanvas(self.frame)
        self.canvas.pack(fill="both", expand=True, padx=8)
        self.canvas.bind_click(lambda e: self._on_click(e, CURRENT))
        self.canvas.bind_right_click(lambda e: self._on_click(e, NEXT))
        self.canvas.bind_motion(self._on_motion)

        self.prompt = ClassPrompt(self.frame, self.frame.winfo_toplevel())

        opts = tk.Frame(self.frame, bg=_BG, padx=8)
        opts.pack(fill="x")
        self.show_boxes_var = tk.BooleanVar(value=True)
        tk.Checkbutton(opts, text="show boxes [Tab]", variable=self.show_boxes_var,
                        command=self._render, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                        activebackground=_BG, activeforeground=_FG, selectcolor="#1a1a22",
                        highlightthickness=0, bd=0).pack(side="left")
        self.assist_var = tk.BooleanVar(value=bool(self._assist_config))
        tk.Checkbutton(opts, text="assist", variable=self.assist_var,
                        command=self._render, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                        activebackground=_BG, activeforeground=_FG, selectcolor="#1a1a22",
                        highlightthickness=0, bd=0).pack(side="left", padx=(12, 0))
        self.assist_status = tk.Label(opts, text="", font=("monospace", 8), fg=_FG_DIM, bg=_BG)
        self.assist_status.pack(side="left", padx=8)
        self.suggest_var = tk.BooleanVar(
            value=bool(suggest_source is not None and suggest_source.available))
        tk.Checkbutton(opts, text="v2 suggestions", variable=self.suggest_var,
                        command=self._render, font=("monospace", 9), fg=_FG_DIM, bg=_BG,
                        activebackground=_BG, activeforeground=_FG, selectcolor="#1a1a22",
                        highlightthickness=0, bd=0,
                        state="normal" if (suggest_source is not None
                                           and suggest_source.available) else "disabled"
                        ).pack(side="left", padx=(12, 0))
        self.suggest_status = tk.Label(opts, text="", font=("monospace", 8), fg=_FG_DIM, bg=_BG)
        self.suggest_status.pack(side="left", padx=8)

        self.status = tk.Label(self.frame, font=("monospace", 9), fg=_FG, bg=_BG,
                                anchor="w", padx=8, pady=6, justify="left")
        self.status.pack(fill="x")

        self._root = self.frame.winfo_toplevel()
        self._root.bind("n", self._on_key_none)
        self._root.bind("u", self._on_key_undo)
        self._root.bind("<BackSpace>", self._on_key_undo)
        self._root.bind("<space>", self._on_key_advance)
        self._root.bind("<Right>", self._on_key_advance)
        self._root.bind("<Tab>", self._on_key_toggle_boxes)
        self._root.bind("s", self._on_key_skip)
        self._root.bind("a", lambda _e: self._decide_proposal("accept"))
        self._root.bind("f", lambda _e: self._decide_proposal("flip"))
        self._root.bind("d", lambda _e: self._decide_proposal("decline"))
        self._root.bind("x", lambda _e: self._decide_proposal("dismiss"))
        # v2 suggestions. `v`/`b` were the free pair: `a`/`f`/`d`/`x` belong
        # to the live-proposal queue, `n`/`s`/`u`/`c` to the label verdicts,
        # `1`-`5`/`qwer`/Enter/Escape to the class prompt (which saves and
        # restores whatever it displaces, so nothing here is lost while it
        # is open) and space/arrows/Tab to navigation.
        self._root.bind("v", self._on_key_accept_suggestions)
        self._root.bind("b", self._on_key_reject_suggestions)

        if self._assist_config and self._assist_config.get("kind") != "none":
            threading.Thread(target=self._build_assist, daemon=True).start()
        self._poll()
        self._render()

    def destroy(self) -> None:
        """Called by `ViewerApp._swap()` when navigating away - never call
        this from within the screen's own "< Back" handler too, or the
        app's swap would destroy an already-destroyed Tk frame."""
        self.prompt.destroy()
        if self._poll_job is not None:
            self._root.after_cancel(self._poll_job)
        for key in ("n", "u", "<BackSpace>", "<space>", "<Right>", "<Tab>", "a", "d", "f", "x",
                    "s", "v", "b"):
            self._root.unbind(key)
        self.frame.destroy()

    # -- episode access (lazy, cached) ---------------------------------------

    def _episode(self, path: Path) -> tuple:
        if path not in self._episode_cache:
            self._episode_cache[path] = read_episode(path)
        return self._episode_cache[path]

    def _current(self) -> tuple[Path, int] | None:
        return self.samples[self.idx] if self.idx < len(self.samples) else None

    def _frame_is_stored(self) -> bool:
        """Whether the displayed sample has pixels at all.

        A pruned episode keeps frames only around its takeover spans, and the
        pool is built over tick indices, so a sample can land on a tick whose
        frame is gone. Labelling it would key a box to an image nobody saw."""
        cur = self._current()
        if cur is None:
            return False
        path, frame_idx = cur
        _manifest, frames, _ticks = self._episode(path)
        return has_frame(frames, frame_idx)

    def _refuse_without_frame(self) -> bool:
        if self._frame_is_stored():
            return False
        self.status.configure(
            text="no frame stored for this tick (pruned episode) - "
                 "press space to skip it", fg=_FAIL)
        return True

    def _frame_boxes(self) -> list[dict]:
        cur = self._current()
        if cur is None:
            return []
        path, frame_idx = cur
        return boxes_of(load_labels(self.labels_path), str(path), frame_idx)

    # -- rendering --------------------------------------------------------------

    def _render(self) -> None:
        cur = self._current()
        done_before = sum(1 for s in self._states.values() if s != "new")
        self.header.configure(text=f"{self.title}: frame {min(self.idx + 1, len(self.samples))}"
                                   f"/{len(self.samples)}   "
                                   f"({len(self._session_frames)} touched this session"
                                   + (f", {done_before} already labelled" if done_before else "")
                                   + ")")
        if cur is None:
            self.canvas.set_gt_boxes([])
            self.status.configure(text="all sampled frames labeled - press < Back", fg=_FG)
            return
        path, frame_idx = cur
        _manifest, frames, ticks = self._episode(path)
        if not has_frame(frames, frame_idx):
            # Pruned tick: show nothing rather than a neighbour's pixels, and
            # say so. Skipping is the operator's key, not ours.
            self.canvas.set_gt_boxes([])
            self.status.configure(
                text=f"{path.name} tick {frame_idx}: no frame stored "
                     f"(pruned episode) - press space to skip", fg=_FAIL)
            return
        self.canvas.show_image(frames[frame_idx])

        # one read for both lookups below - `_frame_boxes()` re-reads on its
        # own for its other callers (`_on_key_undo`), but within a single
        # render there's no edit between the two, so re-reading twice was
        # pure duplicate disk I/O + JSON parsing (2026-08-24 perf pass)
        labels = load_labels(self.labels_path)
        boxes = boxes_of(labels, str(path), frame_idx)
        # arm first: `_draw_boxes` and `_draw_assist` both branch on whether
        # a proposal is pending, so the queue has to be settled before either
        self._arm_suggestions(path, frame_idx, ticks, boxes)
        self._request_assist()
        self._draw_boxes(boxes)
        self._draw_assist()
        record = next((l for l in labels
                       if l["episode"] == str(path) and l["frame_idx"] == frame_idx), None)
        drawn = ", ".join(
            f"{b.get('cls', CURRENT)}/{b.get('occlusion', '?')}"
            + (f"/{b['traversable']}" if b.get("traversable") else "")
            for b in boxes)
        if not drawn:
            drawn = ("SKIPPED - not a negative" if record and is_skipped(record)
                     else "no ring visible" if record else "nothing yet")
        # a targeted list can legitimately contain frames that were already
        # answered in an earlier session - saying so is the difference
        # between "revisiting on purpose" and "about to overwrite by accident"
        was = self._states.get((str(path), frame_idx), "")
        prior = f"   [{was.upper()} BEFORE THIS SESSION]" if was and was != "new" else ""
        self.status.configure(
            text=f"{path}  frame_idx={frame_idx} seq={ticks[frame_idx].seq}   "
                 f"[{drawn}]{prior}\n"
                 f"LMB = current ring   RMB = next ring (one box per class)   "
                 f"n = no ring visible   s = skip (not a negative)   "
                 f"u/backspace = undo   space/-> = next frame   Tab = show/hide boxes\n"
                 f"proposal: a = accept   f = flip class, keep box   d = decline   "
                 f"x/b = dismiss all   v = accept all"
                 + (f"\n{self._notice}" if self._notice else ""),
            fg=_WARN if prior else _FG)

    # -- model assist ----------------------------------------------------------

    def _build_assist(self) -> None:
        """Detector construction loads a real model - off the UI thread."""
        try:
            detector = build_detector(self._assist_config)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI thread
            self._q.put(("assist_error", str(exc)))
            return
        self._q.put(("assist_ready", detector))

    def _request_assist(self) -> None:
        """One inference per displayed **frame**, off the UI thread.

        Keyed on the frame, not on every render: saving a box re-renders the
        same image, and re-requesting there both wasted an inference and
        blanked the proposals mid-frame - so accepting a `current` proposal
        and then a `next` one on the same frame failed on the second.

        Results carry the sequence they were requested at, so a fast walk
        through frames discards stale proposals rather than drawing them on
        the wrong image."""
        if not self._frame_is_stored():
            return                  # pruned tick: no pixels to run on
        cur = self._current()
        if self._assist is None or cur is None or not self.assist_var.get():
            self._assist_boxes = []
            self._assist_frame = None
            return
        if cur == self._assist_frame:
            return          # same image, proposals still valid
        self._assist_boxes = []
        self._assist_frame = cur
        self._assist_seq += 1
        seq = self._assist_seq
        path, frame_idx = cur
        _manifest, frames, ticks = self._episode(path)
        frame = Frame(seq=ticks[frame_idx].seq, t_capture=ticks[frame_idx].t_tick,
                      image=frames[frame_idx], telem=ticks[frame_idx].telem)

        def worker() -> None:
            try:
                boxes = [YoloBox(*b) for b in self._assist.all_boxes(frame, self._assist_floor)]
                if self._assist_cull:
                    # the same culling the detector's output goes through
                    # everywhere else. Here it is worth the most: an incoherent
                    # proposal (one ring offered twice, or two rings both called
                    # `current`) costs a keypress to decline, every frame, and
                    # the roles it assigns drive the proposal's own colour so
                    # the reviewer can see *why* it was offered as it was.
                    boxes = coherent_display(
                        boxes, CoherenceConfig(select_by=self._assist_cull))
            except AttributeError:
                # a head/centroid detector has no all_boxes - fall back to its
                # single fused pick, which is still a usable proposal
                p = self._assist.detect(frame)
                boxes = ([] if p.target_uv is None else
                         [YoloBox(p.target_uv[0], p.target_uv[1], p.target_visible_p,
                                  0.1, 0.1, "")])
            except Exception as exc:  # noqa: BLE001
                self._q.put(("assist_error", str(exc)))
                return
            self._q.put(("assist_boxes", seq, boxes))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        while True:
            try:
                message = self._q.get_nowait()
            except queue.Empty:
                break
            if message[0] == "assist_ready":
                self._assist = message[1]
                self.assist_status.configure(text="assist ready", fg=_FG_DIM)
                self._render()
            elif message[0] == "assist_error":
                self.assist_status.configure(text=f"assist: {message[1]}"[:60], fg=_WARN)
            elif message[0] == "assist_boxes" and message[1] == self._assist_seq:
                self._assist_boxes = message[2]
                # only queue proposals for a frame that has no labels yet -
                # revisiting a finished frame should not re-open a review.
                # And never over the top of a v2 queue mid-review: the two
                # share one queue, so the live detector arriving late must
                # not displace a decision already in front of the user.
                if (not self.prompt.active and not self._frame_boxes()
                        and not (self._queue and self._queue_source == "v2")):
                    self._set_queue(list(self._assist_boxes), "assist",
                                    len(self._assist_boxes))
                self._render()
        self._poll_job = self._root.after(60, self._poll)

    @property
    def _pending(self) -> YoloBox | None:
        """The one proposal currently under decision, if any.

        None once the proposal has been accepted and is being classified:
        the box under the class prompt already *is* that proposal, tinting
        live as the answers come in, so drawing the proposal underneath it
        would be the same box twice."""
        if (not self._reviewing or not self._source_enabled() or not self._queue
                or self._pending_box is not None):
            return None
        return self._queue[0]

    def _source_enabled(self) -> bool:
        """Whether the checkbox behind the queue's own source is ticked.

        Gated per source rather than on `assist_var` alone: unticking the
        live-detector assist must not silence the cached v2 suggestions,
        which are a different source answering with a different cost."""
        if self._queue_source == "v2":
            return self.suggest_var.get()
        if self._queue_source == "assist":
            return self.assist_var.get()
        return False

    def _draw_assist(self) -> None:
        """Draw only the proposal being decided about - nothing else.

        Isolation is the point: with every proposal and every saved box on
        screen at once there was no way to tell which one a keypress applied
        to, and an accepted proposal sat next to the box it had just become."""
        pending = self._pending
        # Drawn through the SUGGESTION overlay (dashed, dimmed, `?`-captioned)
        # rather than as a solid box: a proposal must never be mistakable for
        # a committed label, whichever source produced it.
        self.canvas.set_rich_detections([])
        self.canvas.set_suggestion_boxes(
            [] if pending is None else
            [suggestion_overlay(_box_corners(pending), _box_class(pending), pending.conf)])
        if pending is None:
            self.assist_status.configure(
                text="" if not self._queue_total else "proposals reviewed", fg=_FG_DIM)
            return
        done = self._queue_total - len(self._queue) + 1
        cls = _box_class(pending)
        other = NEXT if cls == CURRENT else CURRENT
        self.assist_status.configure(
            text=f"{self._queue_source or 'proposal'} {done}/{self._queue_total}: "
                 f"{short_class(pending.cls) or 'ring'} {pending.conf:.2f}   "
                 f"a=accept  f=accept as {other}  d=decline  x/b=dismiss all",
            fg=CLASS_COLORS.get(cls, _FG))

    def _decide_proposal(self, action: str) -> None:
        """accept / flip (accept as the other class) / decline / dismiss all.

        `flip` exists because a proposal is often in the right place with the
        wrong class - throwing away a good box over a one-key correction
        would be the worst trade in the loop."""
        if self.prompt.active or not self._decidable(action):
            return
        pending = self._pending
        if action == "dismiss":
            # remembered for the frame, so a revisit (undo, a second box)
            # does not re-offer what was already turned down
            cur = self._current()
            if cur is not None:
                self._suggest_dismissed.add((str(cur[0]), cur[1]))
            self._queue = []
            self._reviewing = False
            self._notice = "proposals dismissed - label this frame by hand"
            self._render()
            return
        self._queue.pop(0)
        if action == "decline":
            self._reviewing = bool(self._queue)
            self._notice = ("declined - next proposal" if self._queue
                            else "declined - no proposals left on this frame")
            self._render()
            return
        cls = _box_class(pending)
        if action == "flip":
            # the geometry is what a detector can answer and the class is what
            # it gets wrong, so a flip keeps the box exactly where it is
            cls = NEXT if cls == CURRENT else CURRENT
        self._ask_and_save(_box_corners(pending), cls)

    # -- perception_v2 suggestions (cached, no detector) -------------------------

    def _arm_suggestions(self, path: Path, frame_idx: int, ticks,
                         boxes: list[dict]) -> None:
        """Load this frame's cached v2 Detection into the review queue.

        Once per frame, not once per render: a render follows every saved
        box, and re-arming there would resurrect the suggestion that had
        just been decided. The queue then drains one decision at a time
        (`_decide_proposal`), which is the whole point of the rework - a
        frame proposing both classes is two sequential decisions, never two
        boxes on screen at once.

        `pending_suggestions` drops the classes the frame already answers,
        so revisiting a labelled frame does not re-open a settled question.
        """
        key = (str(path), frame_idx)
        # Why there is nothing to act on, kept as text so `v`/`a` can say it
        # rather than doing nothing: a key that silently no-ops reads as a
        # broken key, which is exactly how this was reported (2026-08-26).
        self._suggest_reason = ""
        if self._suggest_source is None or not self._suggest_source.available:
            # a missing or misspelled --v2-variant used to show a blank
            # status, so "no cache" was indistinguishable from "no rings"
            self._suggest_reason = (self._suggest_source.note if self._suggest_source
                                    else "no v2 detection cache")
        elif not self.suggest_var.get():
            self._suggest_reason = "v2 suggestions off (tick the box)"
        elif key in self._suggest_dismissed:
            self._suggest_reason = "suggestions dismissed on this frame [b/x]"

        if self._suggest_frame == (path, frame_idx):
            return                      # already armed for this frame
        if self._suggest_reason:
            self._suggest_frame = (path, frame_idx)
            self._set_queue([], "v2", 0)
            return

        found, note = self._suggest_source.for_frame(path, frame_idx, ticks)
        offer = pending_suggestions(found, boxes)
        self._suggest_frame = (path, frame_idx)
        if not offer:
            # an empty list is not a failure - "v2 saw nothing here" is a real
            # answer and a different one from "there is no cache", which is why
            # the note is shown rather than a blank
            self._suggest_reason = ("every suggestion already answered on this frame"
                                    if found else f"v2 proposed nothing here ({note})")
        self._set_queue([_suggestion_box(s) for s in offer], "v2", len(offer))

    def _set_queue(self, boxes: list[YoloBox], source: str, total: int) -> None:
        self._queue = list(boxes)
        self._queue_source = source
        self._queue_total = total
        self._reviewing = bool(self._queue)

    def _on_key_accept_suggestions(self, _event=None) -> None:
        """`v` - bulk shortcut: accept every remaining proposal on the frame.

        The per-proposal `a`/`f`/`d` flow is primary; this is the one-key
        version for a frame whose proposals are all obviously right. Each
        box still goes through the class prompt when the prompt is on, one
        after another (`_accept_queue`)."""
        if self.prompt.active or not self._decidable("accept"):
            return
        pending = [b for b in self._queue]
        n = len(pending)
        self._accept_queue = [(_box_corners(b), _box_class(b)) for b in pending]
        self._set_queue([], self._queue_source, self._queue_total)
        if self._ask_classes:
            # the prompt is modal and takes the keyboard, so a user who did
            # not expect it sees every later keypress do nothing - which is
            # how "v doesn't work" was reported. Say what is happening.
            self._notice = (f"accepted {n} proposal(s) - classify each one "
                            f"(Enter = clear/open), Escape abandons them")
        else:
            self._notice = f"accepted {n} proposal(s) - space/-> for the next frame"
        self._accept_next()
        self._render()

    def _accept_next(self) -> None:
        if not self._accept_queue:
            return
        bbox, cls = self._accept_queue.pop(0)
        self._ask_and_save(bbox, cls)

    def _decidable(self, action: str) -> bool:
        """Whether there is a proposal to act on - and if not, say why.

        Every proposal key routes through this, so none of them can become
        the silent no-op that `v` was."""
        if self._pending is not None:
            return True
        self._notice = (
            f"nothing to {action} - {self._suggest_reason or 'no proposal on this frame'}."
            f"  Draw by hand (LMB current / RMB next), n = no ring, s = skip")
        self._render()
        return False

    def _on_key_reject_suggestions(self, _event=None) -> None:
        """`b` - dismiss every remaining proposal on this frame and label by
        hand. Remembered for the frame, so revisiting it (undo, a second
        box) does not re-offer what was already turned down."""
        if self.prompt.active:
            return
        self._decide_proposal("dismiss")

    # -- interaction --------------------------------------------------------------

    def _on_motion(self, event) -> None:
        self.canvas.update_preview(event)

    def _on_click(self, event, cls: str) -> None:
        if self._refuse_without_frame():
            return
        if self.prompt.active or self._current() is None:
            return
        if self._pending is not None and not self.canvas.has_pending_corner:
            # Drawing your own box answers the proposal: it is declined. But
            # NOT yet - the overlay stays until this box is finished, because
            # swapping it out between the two corner clicks moves the very
            # reference the second click is being aimed against. Popped in
            # `_save_box` once the box actually lands.
            self._decline_after_draw = True
        # `allow_outside`: a ring leaving the frame edge is boxed by dragging
        # PAST the boundary. The corner is pulled back by `clamp_box` below,
        # in normalized space - see boxes_geom.
        px_py = self.canvas.image_coords(event, allow_outside=True)
        if px_py is None:
            return
        px, py = px_py

        # A box started with one button and continued with the other is
        # ambiguous about its class - the new button wins and restarts.
        if self.canvas.has_pending_corner and self.canvas.pending_tag != cls:
            self.canvas.clear_pending()

        if not self.canvas.has_pending_corner:
            self.canvas.start_pending_corner(event, px, py, tag=cls,
                                              color=CLASS_COLORS[cls])
            return

        x0p, y0p = self.canvas.pop_pending_corner()
        path, frame_idx = self._current()
        _manifest, frames, _ticks = self._episode(path)
        h, w = frames[frame_idx].shape[:2]
        x0, x1 = sorted((x0p, px))
        y0, y1 = sorted((y0p, py))
        u0, v0 = to_uv(x0, y0, w, h)
        u1, v1 = to_uv(x1, y1, w, h)
        bbox = clamp_box([u0, v0, u1, v1])
        if is_degenerate(bbox):
            # the whole drag happened outside the frame - it collapses onto
            # the edge, and a zero-area label is worse than no label
            self._notice = "that box is entirely outside the frame - not saved"
            self._render()
            return
        self._ask_and_save(bbox, cls)

    def _draw_boxes(self, boxes: list[dict]) -> None:
        """Saved boxes plus the one being classified, tinted by class:
        left half = occlusion, right half = traversability.

        Suppressed entirely while a proposal decision is pending - see
        `_draw_assist`; only the proposal under review is on screen then."""
        if not self.show_boxes_var.get() or self._pending is not None:
            self.canvas.set_gt_boxes([])
            return
        entries = [box_overlay(b["bbox"], b.get("cls", CURRENT), b.get("occlusion"),
                               b.get("traversable"))
                   for b in boxes]
        if self._pending_box is not None:
            p = self._pending_box
            entries.append(box_overlay(p["bbox"], p["cls"], p.get("occlusion"),
                                        p.get("traversable")))
        self.canvas.set_gt_boxes(entries)

    def _on_key_toggle_boxes(self, _event=None) -> str:
        self.show_boxes_var.set(not self.show_boxes_var.get())
        self._render()
        return "break"      # Tab would otherwise move focus

    def _ask_and_save(self, bbox: list[float], cls: str) -> None:
        if not self._ask_classes:
            # no prompt at all - the box is saved unclassified, which is what
            # "skip class prompt" means. Both axes stay unset rather than
            # defaulted; see labels_io.add_box.
            self._save_box(bbox, cls, None, None)
            return
        self._pending_box = {"bbox": bbox, "cls": cls}
        self._render()

        def changed(occlusion: str | None, traversable: str | None) -> None:
            if self._pending_box is not None:
                self._pending_box["occlusion"] = occlusion
                self._pending_box["traversable"] = traversable
                self._render()

        def done(occlusion: str, traversable: str | None) -> None:
            self._pending_box = None
            self._save_box(bbox, cls, occlusion, traversable)

        def cancelled() -> None:
            self._pending_box = None
            self._reviewing = bool(self._queue)
            # Escape out of one accepted suggestion abandons the rest too:
            # the prompt is modal, so continuing would re-open it immediately
            # on a box the user has no way to have looked at yet.
            self._accept_queue = []
            self._render()

        self.prompt.ask(cls, done, cancelled, on_change=changed)

    def _save_box(self, bbox: list[float], cls: str,
                  occlusion: str | None, traversable: str | None) -> None:
        self.canvas.clear_pending()
        cur = self._current()
        if cur is None:
            return
        if self._refuse_without_frame():
            return
        path, frame_idx = cur
        _manifest, _frames, ticks = self._episode(path)
        add_box(self.labels_path, str(path), frame_idx, ticks[frame_idx].seq,
                bbox, cls, occlusion=occlusion, traversable=traversable)
        self._mark_frame_done()
        if self._decline_after_draw:
            # the hand-drawn box has landed, so the proposal it was drawn
            # over is now answered - only here, never on the first click
            self._decline_after_draw = False
            if self._queue:
                self._queue.pop(0)
        self._reviewing = bool(self._queue)      # on to the next proposal, if any
        self._render()
        self._accept_next()                      # ...and the next accepted suggestion

    def _mark_frame_done(self) -> None:
        """Track this frame once for the session counter/undo, however many
        boxes it ends up with."""
        cur = self._current()
        if cur is None:
            return
        key = (str(cur[0]), cur[1])
        if key not in self._session_frames:
            self._session_frames.append(key)

    def _clear_review(self) -> None:
        """Any decision about this frame's proposals is moot once the frame
        is answered another way."""
        self._queue = []
        self._reviewing = False
        self._accept_queue = []
        self._decline_after_draw = False
        self._notice = ""      # a notice is about the frame it was raised on

    def _on_key_none(self, _event=None) -> None:
        """Explicit "no ring visible" negative - real training signal,
        unlike a frame that was simply never labeled. Finishes the frame, so
        it advances."""
        if self.prompt.active:
            return
        if self._refuse_without_frame():
            return
        self._clear_review()
        cur = self._current()
        if cur is None:
            return
        path, frame_idx = cur
        _manifest, _frames, ticks = self._episode(path)
        set_label(self.labels_path, str(path), frame_idx, ticks[frame_idx].seq, [])
        self._mark_frame_done()
        self.idx += 1
        self._render()

    def _on_key_skip(self, _event=None) -> None:
        """Pass over a frame without asserting anything about it.

        Distinct from `n`: `n` says "there is no ring here" and is training
        signal. `s` says "there is something here I am not labelling yet" -
        the multi-active-ring mode being the case it was built for, where
        calling one gold ring `current` would encode a route choice the
        pixels do not contain."""
        if self.prompt.active:
            return
        self._clear_review()
        cur = self._current()
        if cur is None:
            return
        path, frame_idx = cur
        _manifest, _frames, ticks = self._episode(path)
        skip_frame(self.labels_path, str(path), frame_idx, ticks[frame_idx].seq)
        self._mark_frame_done()
        self.idx += 1
        self._render()

    def _on_key_advance(self, _event=None) -> None:
        """Refuses on an unlabeled frame: silently skipping is how a
        200-frame batch comes back with 180 and nobody notices."""
        if self.prompt.active or self._current() is None:
            return
        self._clear_review()
        path, frame_idx = self._current()
        if not has_label(load_labels(self.labels_path), str(path), frame_idx):
            self.status.configure(
                text="frame not labeled - draw a box (LMB current / RMB next) "
                     "or press 'n' for no ring visible", fg=_WARN)
            return
        self.idx += 1
        self._render()

    def _on_key_undo(self, _event=None) -> None:
        """Peels back one step at a time: pending corner, then the last box
        on this frame, then back to the previous frame."""
        if self.prompt.active:
            return
        self._notice = ""
        if self.canvas.has_pending_corner:
            self.canvas.clear_pending()
            return
        cur = self._current()
        if cur is not None and self._frame_boxes():
            path, frame_idx = cur
            _manifest, _frames, ticks = self._episode(path)
            pop_last_box(self.labels_path, str(path), frame_idx, ticks[frame_idx].seq)
            self._render()
            return
        if not self._session_frames:
            return
        episode_str, frame_idx = self._session_frames.pop()
        remove_label(self.labels_path, episode_str, frame_idx)
        self.idx = max(0, self.idx - 1)
        self._render()
