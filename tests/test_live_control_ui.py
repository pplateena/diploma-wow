"""Live-control UI robustness (2026-08-26), from an evening of real use.

Three separate reports, one theme: the app has to survive being driven hard
between flights.

The session state machine is tested against the REAL methods on a duck-typed
stand-in rather than a constructed window - `_start_session_thread`,
`_session_alive`, `_reap_dead_session`, `_finish_session` and `_handle` touch
only the queue, the thread handle and a handful of widgets, so binding them
to a stub exercises the actual code with no display and no threading of a
whole Tk app. The text-field gestures genuinely need Tk and get a withdrawn
root, skipped where there is no display.
"""
from __future__ import annotations

import json
import queue
import threading
import time

import pytest

from mountnav.actuation.prefs import (
    FORM_KEYS, NEVER_PERSISTED, PERSISTED, load_prefs, restorable, save_prefs,
)
from mountnav.actuation.ui import (
    _FAIL, _FG_DIM, LiveControlApp, format_rule_status,
)


# ---------------------------------------------------------------------------
# 1. sticky form state
# ---------------------------------------------------------------------------

def test_a_round_trip_keeps_the_knobs(tmp_path):
    p = tmp_path / "prefs.json"
    save_prefs({"backend": "mss", "plan_tick_s": "0.025", "chunked": True,
                "dry_run": False}, p)
    assert load_prefs(p) == {"backend": "mss", "plan_tick_s": "0.025",
                             "chunked": True, "dry_run": False}


def test_the_recording_name_is_never_stored(tmp_path):
    """The one field where a stale value writes a LIE to disk: the recording
    name is generated from the policy name, so a remembered one plus a
    changed policy names an episode after a model it does not contain."""
    p = tmp_path / "prefs.json"
    save_prefs({"backend": "portal", "record_name": "live_policy_A_1"}, p)
    stored = load_prefs(p)
    assert stored == {"backend": "portal"}
    assert "record_name" in NEVER_PERSISTED


def test_the_stage_and_detector_panels_are_not_stored(tmp_path):
    """The stage lives in data/stages.json (project structure, not scratch
    UI state) and the detector panels are re-pointed from the stage on every
    change - a second copy of either could only disagree."""
    p = tmp_path / "prefs.json"
    save_prefs({"stage": "mvp", "detector": "yolo", "k_p": "250.0"}, p)
    assert load_prefs(p) == {"k_p": "250.0"}
    for key in ("stage", "detector", "fallback_detector"):
        assert key in NEVER_PERSISTED and key not in PERSISTED


def test_one_screen_writing_its_keys_does_not_wipe_another(tmp_path):
    p = tmp_path / "prefs.json"
    save_prefs({"backend": "mss", "k_p": "250.0"}, p)
    save_prefs({"k_p": "300.0"}, p)
    assert load_prefs(p) == {"backend": "mss", "k_p": "300.0"}


def test_a_malformed_store_yields_the_forms_own_defaults(tmp_path):
    p = tmp_path / "prefs.json"
    p.write_text("{not json")
    assert load_prefs(p) == {}
    p.write_text(json.dumps(["a", "list"]))
    assert load_prefs(p) == {}
    assert load_prefs(tmp_path / "absent.json") == {}


def test_an_unwritable_store_never_breaks_a_flight(tmp_path):
    save_prefs({"backend": "mss"}, tmp_path / "nope" / "x" / "prefs.json")   # no raise


def test_a_policy_that_no_longer_resolves_is_dropped_not_restored():
    """A renamed or archived checkpoint must become an empty field, not a
    name that reads as a deliberate choice and then fails at Start."""
    stored = {"policy": "v2_pass_slide_mid", "backend": "mss"}
    assert restorable(stored, policy_exists=lambda _r: True) == stored
    assert restorable(stored, policy_exists=lambda _r: False) == {"backend": "mss"}


def test_restorable_drops_keys_this_build_does_not_know():
    assert restorable({"who_knows": 1, "backend": "portal"},
                      policy_exists=lambda _r: True) == {"backend": "portal"}


def test_every_persisted_key_is_written_by_the_form():
    """`_save_prefs` and `PERSISTED` must not drift: a key in the list that
    the form never writes is dead, and one the form writes that is not in the
    list is silently discarded on every save."""
    import inspect
    src = inspect.getsource(LiveControlApp._save_prefs)
    for key in FORM_KEYS:
        assert f'"{key}"' in src, f"{key} is a form key but never written"
    written = {l.split('"')[1] for l in src.splitlines()
               if '": self.' in l or '": _policy_name(' in l}
    assert written == set(FORM_KEYS), written.symmetric_difference(FORM_KEYS)


# ---------------------------------------------------------------------------
# 2. the session state machine
# ---------------------------------------------------------------------------

class _StubWidget:
    def __init__(self):
        self.kw: dict = {}

    def configure(self, **kw):
        self.kw.update(kw)

    def cget(self, key):
        return self.kw.get(key, "normal")


class _StubApp:
    """Everything the session state machine touches, and nothing else.

    Binding the real methods here rather than building a window is what lets
    the wedge fix be tested at all: the bug is about which transitions happen
    on which message, and that is pure logic sitting on two attributes.
    """
    _safely = LiveControlApp._safely
    _session_alive = LiveControlApp._session_alive
    _start_session_thread = LiveControlApp._start_session_thread
    _reap_dead_session = LiveControlApp._reap_dead_session
    _finish_session = LiveControlApp._finish_session
    _handle = LiveControlApp._handle

    def __init__(self, connected=True):
        self._q: queue.Queue = queue.Queue()
        self._session_thread = None
        self._stop_event = None
        self._session_dead_polls = 0
        self._last_record_dir = None
        self.grabber = object() if connected else None
        self.monitor = None
        self.logs: list[str] = []
        self.reviewed: list = []
        for name in ("session_status", "status_label", "start_btn", "stop_btn",
                     "speed_btn", "conn_status", "connect_btn", "disconnect_btn"):
            setattr(self, name, _StubWidget())

    def _log(self, msg, error=False):
        self.logs.append(msg)

    def _prompt_review(self, manifest):
        self.reviewed.append(manifest)

    # -- helpers the tests use
    def drain(self):
        """What `_poll` does: handle everything queued, then reap."""
        while True:
            try:
                kind, payload = self._q.get_nowait()
            except queue.Empty:
                break
            self._handle(kind, payload)
        self._reap_dead_session()

    def join(self, timeout=2.0):
        if self._session_thread is not None:
            self._session_thread.join(timeout)


def _running(app):
    """The UI state after Start was pressed, before anything reported."""
    app.start_btn.configure(state="disabled")
    app.stop_btn.configure(state="normal")


def test_a_worker_that_dies_before_reporting_still_ends_the_session():
    """THE wedge. `UInputActuator(...)` sat outside both try blocks on both
    start paths and raises on a /dev/uinput permission problem: the thread
    died with its traceback going to a stderr the UI never shows, nothing was
    queued, and Start stayed disabled while Disconnect refused - for the rest
    of the process's life."""
    app = _StubApp()
    _running(app)

    def worker():
        raise PermissionError("/dev/uinput")

    app._start_session_thread(worker)
    app.join()
    app.drain()

    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"
    assert app.stop_btn.kw["state"] == "disabled"
    assert any("PermissionError" in m and "/dev/uinput" in m for m in app.logs)


def test_a_worker_that_returns_early_still_ends_the_session():
    """`policy_error` / `detector_error` return from the middle of the worker.
    The transition rides a `finally`, so an early return cannot skip it."""
    app = _StubApp()
    _running(app)

    def worker():
        app._q.put(("policy_error", "ValueError: gate columns disagree"))
        return

    app._start_session_thread(worker)
    app.join()
    app.drain()
    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"
    assert any("gate columns disagree" in m for m in app.logs)


def test_the_v2_load_time_guards_stay_hard_errors_but_leave_the_ui_usable():
    """Each of these is a deliberate refusal to fly a policy against the
    wrong sensor. They must keep refusing - and must leave Start pressable."""
    for message in ("FileNotFoundError: no data/detections/hybrid/v/meta.json",
                    "ValueError: gate columns disagree: checkpoint stored (2, 5)",
                    "ValueError: gate column '@cur.recency:0.30' carries "
                    "normalization"):
        app = _StubApp()
        _running(app)
        app._start_session_thread(
            lambda m=message: app._q.put(("policy_error", m)))
        app.join()
        app.drain()
        assert app.start_btn.kw["state"] == "normal", message
        assert any(message in m for m in app.logs)


def test_a_worker_killed_by_a_base_exception_still_reports():
    """`except Exception` would not have caught this, and a worker that dies
    silently is exactly what the guarantee exists to prevent."""
    app = _StubApp()
    _running(app)
    app._start_session_thread(lambda: (_ for _ in ()).throw(SystemExit(2)))
    app.join()
    app.drain()
    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"


def test_a_normal_run_ends_once_and_prompts_for_a_review():
    app = _StubApp()
    _running(app)
    app._start_session_thread(
        lambda: app._q.put(("session_done", {"n_frames": 12})))
    app.join()
    app.drain()
    assert app.reviewed == [{"n_frames": 12}]
    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"
    # the backstop did not also fire: exactly one ending
    assert not any("without reporting" in m for m in app.logs)


def test_a_review_dialog_that_throws_cannot_leave_the_session_running():
    """`session_done` used to both end the session and open the modal, so an
    exception in the modal skipped the transition."""
    app = _StubApp()
    _running(app)

    def boom(_manifest):
        raise RuntimeError("review dialog exploded")

    app._prompt_review = boom
    app._start_session_thread(lambda: app._q.put(("session_done", {})))
    app.join()
    with pytest.raises(RuntimeError):
        app.drain()                      # `_poll` swallows this; the stub does not
    app.drain()                          # the queued `session_ended` is still there
    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"


def test_disconnect_is_not_refused_by_a_dead_thread_handle():
    """"can't disconnect": the gate read `self._session_thread is not None`,
    which stays true forever once a worker dies without reporting."""
    app = _StubApp()
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    app._session_thread = dead
    assert app._session_alive() is False
    assert app._session_thread is None


def test_a_live_thread_still_blocks_disconnect():
    app = _StubApp()
    release = threading.Event()
    alive = threading.Thread(target=release.wait, daemon=True)
    alive.start()
    app._session_thread = alive
    try:
        assert app._session_alive() is True
    finally:
        release.set()
        alive.join(timeout=2.0)


def test_the_backstop_restores_the_ui_when_the_message_never_arrives():
    """Belt and braces: even if the terminal message is lost entirely, the
    poll loop notices the dead thread and restores the UI."""
    app = _StubApp()
    _running(app)
    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    app._session_thread = dead

    app._reap_dead_session()                      # first sighting: wait
    assert app._session_thread is dead
    assert app.start_btn.kw["state"] == "disabled"

    app._reap_dead_session()                      # second: act
    assert app._session_thread is None
    assert app.start_btn.kw["state"] == "normal"
    assert any("without reporting" in m for m in app.logs)


def test_the_backstop_does_not_fire_on_the_normal_ending():
    """The race it must not lose: the worker queues its ending and only THEN
    exits, so a single-poll check would call a live ending a lost one."""
    app = _StubApp()
    _running(app)
    app._start_session_thread(lambda: app._q.put(("session_done", None)))
    app.join()
    for _ in range(3):
        app.drain()
        time.sleep(0.01)
    assert not any("without reporting" in m for m in app.logs)


def test_a_button_callback_that_throws_unsticks_itself():
    """The third wedge class: `_on_start` disables Start and then does half a
    dozen more things before the worker exists. An exception in that gap left
    Start disabled with no thread to reap - and Tk prints the traceback to a
    stderr the app does not show, so there was no message either."""
    app = _StubApp()

    def half_started():
        app.start_btn.configure(state="disabled")
        raise ValueError("something in the form")

    half_started.__name__ = "_on_start"
    app._safely(half_started)
    assert app.start_btn.kw["state"] == "normal"
    assert any("_on_start failed" in m and "something in the form" in m
               for m in app.logs)


def test_a_failing_callback_does_not_disturb_a_running_session():
    """`_safely` repairs the form only when nothing is actually running -
    otherwise a failed `gen` click would re-enable Start mid-flight."""
    app = _StubApp()
    _running(app)
    release = threading.Event()
    alive = threading.Thread(target=release.wait, daemon=True)
    alive.start()
    app._session_thread = alive
    try:
        app._safely(lambda: (_ for _ in ()).throw(ValueError("gen blew up")))
        assert app.start_btn.kw["state"] == "disabled"
    finally:
        release.set()
        alive.join(timeout=2.0)


def test_the_backstop_also_unsticks_a_form_locked_with_no_thread_at_all():
    """Same repair from the outside, so the class is closed even for a path
    that never reaches `_safely`."""
    app = _StubApp()
    _running(app)
    assert app._session_thread is None
    app._reap_dead_session()
    assert app.start_btn.kw["state"] == "normal"
    assert any("left disabled with nothing running" in m for m in app.logs)


def test_the_backstop_leaves_a_disconnected_form_alone():
    """Start is legitimately disabled with no thread whenever the app is not
    connected - that is not a wedge and must not be "repaired" into an
    enabled button with no grabber behind it."""
    app = _StubApp(connected=False)
    _running(app)
    app._reap_dead_session()
    assert app.start_btn.kw["state"] == "disabled"
    assert not app.logs


# ---------------------------------------------------------------------------
# 2b. the speed rule in the policy status line (2026-08-27)
#
# From a live flight: "by the 50% mark speed control seemed to fell off ...
# need active live metrics on ruling state in ui control". The rule had no
# presence in a policy flight's status line at all, so an un-armed SLOW - the
# rescue rule unable to fire - was invisible. `format_rule_status` is the
# whole formatting decision, and it is pure, so it is tested without Tk; the
# `status` branch is then checked through the real `_handle`.
# ---------------------------------------------------------------------------

def _rule(**over):
    r = {"speed": 43.6, "grounded": False, "in_race": True, "slow_armed": True,
         "slow_off_s": None, "slow_rearm_s": 8.0, "last_ability": "surge",
         "since_last_s": 3.2, "counts": {"surge": 2}, "reason": "cooldown"}
    r.update(over)
    return r


def test_no_rule_means_no_suffix_and_the_default_colour():
    text, fg = format_rule_status(None)
    assert text == "" and fg == _FG_DIM


def test_an_armed_rule_reads_as_one_compact_suffix():
    text, fg = format_rule_status(_rule())
    assert text == ("  | spd= 43.6 air  SLOW:armed  last=surge 3.2s ago  "
                    "[surge:2]  cooldown")
    assert fg == _FG_DIM


def test_an_unarmed_slow_shouts_and_turns_the_line_red():
    """THE point of the change. 'The rescue is currently disabled' has to be
    visible at a glance in a line of eight other fields."""
    text, fg = format_rule_status(_rule(slow_armed=False, slow_off_s=5.1,
                                        reason="nothing to do"))
    assert "!! SLOW OFF 5.1/8s !!" in text
    assert fg == _FAIL


def test_a_speed_only_rearm_omits_the_timer_it_does_not_have():
    text, _ = format_rule_status(_rule(slow_armed=False, slow_off_s=12.0,
                                       slow_rearm_s=None))
    assert "!! SLOW OFF 12.0s !!" in text


def test_missing_telemetry_degrades_rather_than_crashing():
    text, _ = format_rule_status(_rule(speed=None, grounded=None,
                                       last_ability=None, since_last_s=None,
                                       counts={}))
    assert "spd=  n/a ?" in text and "last=none yet" in text and "[-]" in text


def test_the_grounded_flag_reads_as_a_word():
    assert " gnd  " in format_rule_status(_rule(grounded=True))[0]
    assert " air  " in format_rule_status(_rule(grounded=False))[0]


_BASE_STATUS = {"hz": 30.0, "armed": True, "state": "plan7[2]", "dyaw": 1.25,
                "dpitch": -0.5, "injected": None}


def test_a_status_without_a_rule_is_byte_identical_to_the_old_line():
    """A flight with the rule off must print exactly what it printed before
    the rule could be shown at all."""
    app = _StubApp()
    app._handle("status", dict(_BASE_STATUS))
    assert app.status_label.kw["text"] == \
        "30.0Hz  armed=True  state=plan7[2]  dyaw=1.2  dpitch=-0.5"
    assert app.status_label.kw["fg"] == _FG_DIM


def test_a_rule_on_flight_appends_the_suffix():
    app = _StubApp()
    app._handle("status", {**_BASE_STATUS, "rule": _rule()})
    text = app.status_label.kw["text"]
    assert text.startswith("30.0Hz  armed=True  state=plan7[2]  dyaw=1.2  dpitch=-0.5  | ")
    assert "SLOW:armed" in text and "cooldown" in text


def test_the_red_line_does_not_persist_into_the_next_status():
    """The label keeps whatever colour it was last given, so an un-armed
    stretch that recovers - or a following flight with no rule at all - would
    stay red if the colour were only set on the alarm."""
    app = _StubApp()
    app._handle("status", {**_BASE_STATUS,
                           "rule": _rule(slow_armed=False, slow_off_s=2.0)})
    assert app.status_label.kw["fg"] == _FAIL
    app._handle("status", {**_BASE_STATUS, "rule": _rule()})
    assert app.status_label.kw["fg"] == _FG_DIM
    app._handle("status", dict(_BASE_STATUS))
    assert app.status_label.kw["fg"] == _FG_DIM


def test_start_stays_disabled_while_disconnected():
    """Restoring the UI must not offer Start when there is nothing to grab."""
    app = _StubApp(connected=False)
    _running(app)
    app._start_session_thread(lambda: (_ for _ in ()).throw(OSError("boom")))
    app.join()
    app.drain()
    assert app.start_btn.kw["state"] == "disabled"


# ---------------------------------------------------------------------------
# 3. text fields
# ---------------------------------------------------------------------------

tk = pytest.importorskip("tkinter")


# `root` - a withdrawn top-level window, one per test - comes from
# `tests/conftest.py`, which shares one Tcl interpreter across the session
# and honours `MOUNTNAV_NO_GUI_TESTS`.


def _clipboard(root, text):
    root.clipboard_clear()
    root.clipboard_append(text)


# `event_generate` is only used where it actually dispatches. On a withdrawn,
# unmapped root it delivers `<<Paste>>` to a widget that owns a selection but
# not otherwise, and never delivers plain key events to widget bindings at
# all - a property of the harness, not of the app, since the real gesture
# arrives at a mapped widget with focus. So behaviour is asserted by calling
# the handlers on real widgets (real selections, real clipboard) and wiring is
# asserted separately, which together cover what one synthetic event would.

def test_the_stock_binding_really_does_leave_the_old_text_behind(root):
    """The reported behaviour, reproduced on this Tk (9.0.2) with NO fix
    applied - so the rest of these tests are pinning a real bug rather than a
    platform difference somebody once read about."""
    e = tk.Entry(root)
    e.insert(0, "old text")
    e.select_range(0, "end")
    _clipboard(root, "new")
    e.event_generate("<<Paste>>")
    assert e.get() == "old textnew"          # the old text is still there


def test_paste_replaces_the_selection_in_an_entry(root):
    from mountnav.actuation.tk_fields import bind_text_editing

    e = bind_text_editing(tk.Entry(root))
    e.insert(0, "old text")
    e.select_range(0, "end")
    _clipboard(root, "new")
    e.event_generate("<<Paste>>")            # dispatches: the widget owns a selection
    assert e.get() == "new"


def test_paste_replaces_a_partial_selection(root):
    from mountnav.actuation.tk_fields import paste_over_selection

    e = tk.Entry(root)
    e.insert(0, "keep DROP keep")
    e.select_range(5, 9)
    _clipboard(root, "NEW")
    paste_over_selection(e)
    assert e.get() == "keep NEW keep"


def test_paste_without_a_selection_inserts_at_the_cursor(root):
    from mountnav.actuation.tk_fields import paste_over_selection

    e = tk.Entry(root)
    e.insert(0, "ab")
    e.icursor(1)
    _clipboard(root, "X")
    paste_over_selection(e)
    assert e.get() == "aXb"


def test_paste_replaces_the_selection_in_the_notes_box(root):
    """The review dialog's notes field is a `Text`, which has entirely
    different selection APIs - one helper has to cover both."""
    from mountnav.actuation.tk_fields import paste_over_selection

    t = tk.Text(root)
    t.insert("1.0", "old notes")
    t.tag_add("sel", "1.0", "end-1c")
    _clipboard(root, "new notes")
    paste_over_selection(t)
    assert t.get("1.0", "end-1c") == "new notes"


def test_paste_replaces_the_selection_in_an_editable_combobox(root):
    """Every review axis is a `state="normal"` combobox, i.e. a text field."""
    from tkinter import ttk

    from mountnav.actuation.tk_fields import paste_over_selection

    cb = ttk.Combobox(root, values=["a", "b"])
    cb.insert(0, "old")
    cb.select_range(0, "end")
    _clipboard(root, "typed")
    paste_over_selection(cb)
    assert cb.get() == "typed"


def test_an_empty_clipboard_pastes_nothing_rather_than_raising(root):
    from mountnav.actuation.tk_fields import paste_over_selection

    e = tk.Entry(root)
    e.insert(0, "keep")
    root.clipboard_clear()
    assert paste_over_selection(e) == "break"
    assert e.get() == "keep"


def test_select_all_and_clear_work_on_both_widget_kinds(root):
    from mountnav.actuation.tk_fields import clear_all, select_all

    e = tk.Entry(root)
    e.insert(0, "select me")
    select_all(e)
    assert e.selection_present()
    assert (e.index("sel.first"), e.index("sel.last")) == (0, len("select me"))
    clear_all(e)
    assert e.get() == ""

    t = tk.Text(root)
    t.insert("1.0", "select me")
    select_all(t)
    assert t.get("sel.first", "sel.last") == "select me"
    clear_all(t)
    assert t.get("1.0", "end-1c") == ""


@pytest.mark.parametrize("gesture", ["<<Paste>>", "<Control-a>", "<Control-A>",
                                     "<Control-u>"])
def test_every_gesture_is_actually_bound(root, gesture):
    from mountnav.actuation.tk_fields import bind_text_editing

    assert bind_text_editing(tk.Entry(root)).bind(gesture)


def test_the_fix_reaches_the_fields_the_user_types_in(root):
    """A helper nothing calls fixes nothing: the app's own factory, the notes
    box and the review comboboxes must all carry the bindings."""
    from tkinter import ttk

    from mountnav.actuation.tk_fields import bind_text_editing
    from mountnav.actuation.ui import _entry

    assert _entry(root, tk.StringVar()).bind("<<Paste>>")
    # the two widget kinds the review dialog builds, through the same helper
    assert bind_text_editing(tk.Text(root)).bind("<<Paste>>")
    assert bind_text_editing(ttk.Combobox(root)).bind("<<Paste>>")


def test_the_plan_row_fields_type_to_search(app):
    """All five of course / mount / mode / section / regime, in the window as
    it is actually built - the rule itself is covered in
    `test_name_typeahead.py`. Still editable: the first flight of a new course
    is typed into these, so filtering may only narrow the suggestions."""
    from tkinter import ttk

    def descendants(w):
        for child in w.winfo_children():
            yield child
            yield from descendants(child)

    window, _store = app
    fields = [w for w in descendants(window.root)
              if isinstance(w, ttk.Combobox) and w.bind("<KeyRelease>")]
    assert len(fields) == 5, [list(w["values"]) for w in fields]
    assert all(str(w.cget("state")) == "normal" for w in fields)
    assert any("default" in list(w["values"]) for w in fields)      # mode
    assert all(w.bind("<<Paste>>") for w in fields)   # composed, not replaced


def test_paste_replaces_a_partial_selection_in_a_text_box(root):
    """`Text` indices are "line.col", so the cursor move has to speak both
    index languages."""
    from mountnav.actuation.tk_fields import paste_over_selection

    t = tk.Text(root)
    t.insert("1.0", "first line\nsecond line")
    t.tag_add("sel", "2.0", "2.6")
    _clipboard(root, "SECOND")
    paste_over_selection(t)
    assert t.get("1.0", "end-1c") == "first line\nSECOND line"


# --- the whole window, built once ------------------------------------------
# Never against the real prefs file or the real data/stages.json: constructing
# the app calls `set_active_stage`, which REWRITES data/stages.json, and the
# user labels against that file. Same lesson as the picker's prefs isolation.

@pytest.fixture
def _app_env(tk_interpreter, tmp_path, monkeypatch):
    """Everything `LiveControlApp()` must not be allowed to touch for real.

    `tk_interpreter` is depended on only for its skip-when-headless guard -
    the app builds its own `tk.Tk()`, it does not use this one.
    """
    from mountnav.actuation import ui as ui_mod

    monkeypatch.setattr(ui_mod, "set_active_stage", lambda *_a, **_k: None)
    store = tmp_path / "prefs.json"
    monkeypatch.setattr(ui_mod, "load_prefs", lambda *_a: load_prefs(store))
    monkeypatch.setattr(ui_mod, "save_prefs", lambda values: save_prefs(values, store))
    return ui_mod, store


@pytest.fixture
def app(_app_env, monkeypatch):
    """The whole window, built for real - minus the one-time geometry pass.

    `_autosize()` is `update_idletasks()` plus four `winfo_*` reads, and that
    forces Tk to realize every widget: measured 2026-08-27 it is 1.85 s of a
    1.95 s construction, paid once per test that wants the window. Nothing
    below asserts on geometry, and the window is never shown, so it is
    stubbed out here and covered once, on its own, by
    `test_the_window_sizes_itself_to_its_content` - which is the only test
    that has ever been about sizing.
    """
    ui_mod, store = _app_env
    monkeypatch.setattr(ui_mod.LiveControlApp, "_autosize", lambda _self: None)
    built = LiveControlApp()
    built.root.withdraw()
    try:
        yield built, store
    finally:
        built._closing = True
        built.root.destroy()


def test_the_window_sizes_itself_to_its_content(_app_env):
    """The real `_autosize`, once. Hardcoded geometry clipped fields and let
    the log take whatever was left (2026-08-24), so the window is fitted to
    what its widgets ask for, floored at the documented minimum and capped
    at the screen. A collapsed 1x1 window is what a missing
    `update_idletasks` produces - every widget reports 1x1 before geometry
    propagation has run."""
    built = LiveControlApp()
    try:
        built.root.withdraw()
        # The window is never mapped, so `geometry()` still reads 1x1 - what
        # is observable is that geometry propagation RAN (the widget tree
        # asks for a real width, not the 200 an unrealized one reports) and
        # that the floors were applied on top of it.
        assert built.root.winfo_reqwidth() >= 720
        assert built.root.winfo_reqheight() > 160
        assert built.root.minsize() == (720, 560)
        assert built.root.winfo_reqwidth() <= built.root.winfo_screenwidth()
    finally:
        built._closing = True
        built.root.destroy()


def test_the_window_builds_and_starts_idle(app):
    built, _store = app
    assert built.start_btn.cget("state") == "disabled"      # not connected yet
    assert built.stop_btn.cget("state") == "disabled"
    assert built.record_dir_var.get() == ""                 # never remembered
    assert not built._session_alive()


def test_starting_a_session_remembers_the_form_and_a_restart_restores_it(app):
    built, store = app
    built.backend_var.set("mss")
    built.plan_tick_var.set("0.025")
    # `execution` is the named mode that replaced the `chunked` boolean
    # (2026-08-26); the boolean is still READ on restore (LEGACY_KEYS) but the
    # form has not written it since, and this test was still setting it.
    built.execution_var.set("chunked")
    built.k_p_var.set("250.0")
    built.record_dir_var.set("live_policy_something_3")
    built._save_prefs()

    stored = load_prefs(store)
    assert stored["backend"] == "mss" and stored["plan_tick_s"] == "0.025"
    assert stored["execution"] == "chunked" and stored["k_p"] == "250.0"
    assert "record_name" not in stored and "stage" not in stored

    # what a relaunch would put back into the form
    values = restorable(stored, policy_exists=lambda _r: True)
    assert values["backend"] == "mss"
    assert values["plan_tick_s"] == "0.025"


def test_a_remembered_number_comes_back_as_the_string_the_field_wants(app):
    """JSON hands back whatever it stored; a `StringVar` fed a float would
    show a value that differs from the one that was typed."""
    built, _store = app
    built._prefs = {"plan_tick_s": 0.025, "chunked": 1}
    assert built._pref("plan_tick_s", "0.021") == "0.025"
    assert built._pref("chunked", False) is True
    assert built._pref("absent", "fallback") == "fallback"


def test_disconnect_when_a_close_throws_still_finishes_the_teardown(app):
    """A grabber that raises on close used to leave the monitor open, the
    buttons untouched and no way forward."""
    built, _store = app

    class Angry:
        closed = False

        def close(self):
            raise RuntimeError("portal is gone")

    class Quiet:
        closed = False

        def close(self):
            self.closed = True

    monitor = Quiet()
    built.grabber, built.monitor = Angry(), monitor
    built.disconnect_btn.configure(state="normal")
    built._on_disconnect()

    assert monitor.closed, "the second close must still run"
    assert built.grabber is None and built.monitor is None
    assert built.connect_btn.cget("state") == "normal"
    assert built.disconnect_btn.cget("state") == "disabled"
    assert any("portal is gone" in m for m in _log_text(built).splitlines())


def test_a_handler_that_raises_does_not_stop_the_poll_loop(app):
    """The loop is the only thing that can move the UI out of "running", so
    an exception in one handler used to freeze every later message."""
    built, _store = app
    built._q.put(("session_done", {}))          # `_prompt_review` will throw
    built._q.put(("log", "still delivered"))

    def boom(_manifest):
        raise RuntimeError("kaboom")

    built._prompt_review = boom
    built._poll()

    text = _log_text(built)
    assert "internal error handling 'session_done'" in text
    assert "still delivered" in text            # the loop kept going


def _log_text(built) -> str:
    return built.log.get("1.0", "end-1c")


def test_the_review_dialog_builds_its_fields_through_the_helper():
    """Pins the wiring in the dialog itself, which cannot be constructed here
    without a session to review."""
    import inspect

    src = inspect.getsource(LiveControlApp._review_dialog)
    assert src.count("bind_text_editing") == 2, "notes box and combobox"


# ---------------------------------------------------------------------------
# 4. the flown configuration (2026-08-26)
# ---------------------------------------------------------------------------
# Written against a real analysis failure: `ensemble_decay` was 1.0 across the
# ev2/ev3 flights and 0.3 across ev4, nobody noticed, and two model-side
# changes were credited with an improvement the executor had produced. Then a
# single-step flight of an unchanged checkpoint measured 2.80 -> 1.02 yaw
# reversals/s, larger than every model-side effect that week. devlog
# 2026-08-26 03:00 / 03:20.

from mountnav.actuation.flight_config import (           # noqa: E402
    FIELDS, FOOTER, HEADER, REQUIRED_POLICY_KEYS, changed_lines, form_banner,
    snapshot, summary_lines, verify_manifest, warnings,
)

_EV4 = {
    "policy": "v2_pass_slide_mid", "policy_kind": "hybrid", "horizon": 8,
    "perception": "v2", "detections": "density_lb050_p098_pk050_cur020_nex040",
    "gate": "sliding", "gate_alpha": 0.1, "gate_tau": 0.3,
    "sensor_mismatches": [],
    "execution": "chunked", "temporal_ensemble": True, "ensemble_decay": 0.3,
    "ensemble_max_plans": 8, "latency_compensate": False, "plan_tick_s": 0.021,
    "pitch_sign": 1.0, "counts_per_degree": 7.98, "backend": "portal",
    "toggle_key": "KEY_F3", "record_on_arm": True,
    "recording": "data/episodes/ev4_slide_a01_vakthros", "dry_run": False,
}


def test_the_summary_is_one_greppable_block():
    lines = summary_lines(_EV4)
    assert lines[0] == HEADER and lines[-1] == FOOTER
    assert not any(HEADER in l for l in lines[1:-1]), "one block, not many"


def test_the_summary_carries_every_setting_that_changes_behaviour():
    """The list the coordinator named, plus what the manifest audit added."""
    text = "\n".join(summary_lines(_EV4))
    for expected in ("v2_pass_slide_mid", "hybrid", "horizon", "v2",
                     "density_lb050_p098_pk050_cur020_nex040", "sliding",
                     "0.1", "chunked", "ensemble", "0.3", "8", "0.021",
                     "pitch sign", "portal", "REAL"):
        assert expected in text, expected


def test_injection_is_stated_positively_not_as_a_double_negative():
    """"dry_run: False" is the wrong way round in the one place where
    misreading it costs an evening of flights that steered nothing."""
    assert "INJECTION             REAL" in "\n".join(summary_lines(_EV4))
    dry = "\n".join(summary_lines({**_EV4, "dry_run": True}))
    assert "NONE (DRY RUN)" in dry and "False" not in dry


def test_a_blank_recording_name_says_so_in_the_block():
    assert "NOT RECORDING" in "\n".join(summary_lines({**_EV4, "recording": ""}))


def test_a_pursuit_flight_prints_its_own_settings_and_not_the_policys():
    pursuit = {"steering": "pursuit", "detector": "yolo", "k_p": 200.0,
               "k_lead": 3.0, "backend": "portal", "dry_run": False}
    text = "\n".join(summary_lines(pursuit))
    assert "k_p" in text and "ensemble" not in text


def test_the_ev4_confound_would_have_been_caught_at_start():
    """THE test. Same policy, same everything, one silently different
    executor setting - the exact shape of the failure."""
    previous = {**_EV4, "ensemble_decay": 1.0}
    lines = changed_lines(previous, _EV4)
    assert len(lines) == 2, lines            # header + the one change
    assert "ensemble decay" in lines[1]
    assert "1.0 -> 0.3" in lines[1]
    assert lines[1].lstrip().startswith("!"), "executor settings are marked"


def test_a_changed_policy_drags_its_whole_set_into_view():
    """Not noise: seeing everything a policy switch changed is what makes one
    unexpected extra line stand out."""
    previous = {**_EV4, "policy": "policy_fac_gateany_a01", "perception": "v1",
                "gate": "any", "ensemble_decay": 1.0}
    text = "\n".join(changed_lines(previous, _EV4))
    assert "policy_fac_gateany_a01 -> v2_pass_slide_mid" in text
    assert "v1 -> v2" in text
    assert "any -> sliding" in text
    assert "1.0 -> 0.3" in text


def test_checkpoint_derived_changes_are_not_marked_volatile():
    """The mark means "nothing about the model recorded this", i.e. the
    settings that drift without a decision."""
    previous = {**_EV4, "gate": "any", "ensemble_decay": 1.0}
    marked = [l for l in changed_lines(previous, _EV4) if l.lstrip().startswith("!")]
    assert len(marked) == 1 and "ensemble decay" in marked[0]


def test_an_identical_configuration_says_nothing():
    assert changed_lines(_EV4, dict(_EV4)) == []


def test_the_first_ever_flight_has_nothing_to_compare_against():
    assert changed_lines({}, _EV4) == []


def test_a_setting_appearing_or_disappearing_counts_as_a_change():
    """Switching execution mode drops `ensemble_decay` to None; that is a
    mode switch and exactly what wants seeing."""
    previous = {**_EV4}
    now = {**_EV4, "execution": "single_step", "temporal_ensemble": None,
           "ensemble_decay": None}
    text = "\n".join(changed_lines(previous, now))
    assert "chunked -> single_step" in text and "0.3 -> -" in text


def test_snapshot_round_trips_through_the_diff():
    assert changed_lines(snapshot(_EV4), _EV4) == []


def test_snapshot_keeps_only_known_fields():
    assert "kind" not in snapshot({**_EV4, "kind": "live_policy"})


# --- warnings, every number measured ---------------------------------------

def test_single_step_with_v2_perception_is_called_out_with_its_numbers():
    text = " ".join(warnings({**_EV4, "execution": "single_step"}))
    assert "32.5" in text and "45.6" in text and "2.80" in text


def test_single_step_with_v1_is_not_warned_about():
    """The measurement is about v2's inline detector cost, not about
    single-step in general - v1 skipped a head on hit ticks."""
    assert not warnings({**_EV4, "execution": "single_step", "perception": "v1"})


def test_chunked_without_the_ensemble_is_named_as_the_untested_cell():
    text = " ".join(warnings({**_EV4, "temporal_ensemble": False}))
    assert "never flown" in text


def test_dry_run_and_sensor_drift_are_warned_about():
    assert any("DRY RUN" in w for w in warnings({**_EV4, "dry_run": True}))
    assert any("SENSOR DRIFT" in w
               for w in warnings({**_EV4, "sensor_mismatches": ["yolo changed"]}))


def test_a_clean_configuration_warns_about_nothing():
    assert warnings(_EV4) == []


# --- the manifest is the durable record ------------------------------------

def test_the_manifest_audit_names_what_is_missing():
    assert verify_manifest(_EV4) == []
    incomplete = {k: v for k, v in _EV4.items() if k != "ensemble_decay"}
    assert verify_manifest(incomplete) == ["ensemble_decay"]


def test_every_required_key_is_a_declared_field():
    keys = {f.key for f in FIELDS}
    assert set(REQUIRED_POLICY_KEYS) <= keys


def test_the_executor_settings_are_all_required_and_all_volatile():
    """They are the ones that drift and the ones that dominate the metric, so
    neither the manifest nor the diff may treat them as optional."""
    executor = {f.key for f in FIELDS if f.group == "execution"}
    assert executor <= set(REQUIRED_POLICY_KEYS)
    assert all(f.volatile for f in FIELDS if f.group == "execution")


def test_the_banner_shows_the_executor_and_the_policy():
    text, warn = form_banner({"steering": "policy", "policy": "v2_pass_slide_mid",
                              "execution": "chunked", "temporal_ensemble": True,
                              "ensemble_decay": "0.3", "ensemble_max_plans": "8",
                              "plan_tick_s": "0.021", "dry_run": False})
    assert warn is False
    for expected in ("v2_pass_slide_mid", "chunked", "0.3", "8", "0.021"):
        assert expected in text


def test_the_banner_leads_with_dry_run():
    text, warn = form_banner({"steering": "policy", "policy": "p",
                              "execution": "chunked", "dry_run": True})
    assert warn is True and text.startswith("DRY RUN")


def test_the_banner_says_when_the_ensemble_is_off():
    text, _ = form_banner({"steering": "policy", "policy": "p",
                           "execution": "chunked", "temporal_ensemble": False})
    assert "no ensemble" in text


# --- prefs carry the new control -------------------------------------------

def test_execution_persists_as_a_named_mode(tmp_path):
    p = tmp_path / "prefs.json"
    save_prefs({"execution": "chunked"}, p)
    assert load_prefs(p)["execution"] == "chunked"


def test_the_last_flight_snapshot_persists_for_the_next_comparison(tmp_path):
    p = tmp_path / "prefs.json"
    save_prefs({"last_flight": snapshot(_EV4)}, p)
    assert load_prefs(p)["last_flight"]["ensemble_decay"] == 0.3


# --- the form, built (GUI) --------------------------------------------------

def test_the_banner_is_on_screen_and_tracks_dry_run(app):
    """Dry run PERSISTS now, so it can be inherited from last night without a
    decision. A log line at Start is not enough - it has to be visible in the
    form before anyone presses anything."""
    from mountnav.actuation import ui as ui_mod

    built, _store = app
    built.steering_var.set("policy")
    built.dry_run_var.set(False)
    assert built.banner.cget("text").startswith("about to fly")

    built.dry_run_var.set(True)
    assert built.banner.cget("text").startswith("DRY RUN")
    assert str(built.banner.cget("bg")) == ui_mod._FAIL, "and it is not subtle"

    built.dry_run_var.set(False)
    assert str(built.banner.cget("bg")) == ui_mod._BG


def test_the_banner_follows_the_executor_controls(app):
    built, _store = app
    built.steering_var.set("policy")
    built.execution_var.set("chunked")
    built.ensemble_var.set(True)
    built.ensemble_decay_var.set("1.0")
    assert "decay 1.0" in built.banner.cget("text")
    built.ensemble_decay_var.set("0.3")
    assert "decay 0.3" in built.banner.cget("text")
    built.execution_var.set("single_step")
    assert "single_step" in built.banner.cget("text")


def test_execution_is_a_named_mode_not_a_buried_checkbox(app):
    """It changed generations apart without anyone noticing and turned out to
    dominate the metric, so it is a labelled control alongside the ensemble
    settings rather than the third of five checkboxes."""
    built, _store = app
    assert built.execution_var.get() in ("chunked", "single_step")
    labels = [w.cget("text") for w in built._checks.winfo_children()]
    assert not any("chunked" in str(t) for t in labels)


def test_a_store_written_before_execution_became_a_mode_still_restores(app):
    built, store = app
    save_prefs({"chunked": True}, store)
    # the form reads the legacy boolean as the fallback for the new key, so a
    # prefs file written before execution became a named mode still restores
    built._prefs = restorable(load_prefs(store), policy_exists=lambda _r: True)
    assert built._pref("chunked", False) is True
    assert built._pref("execution", "chunked" if built._pref("chunked", False)
                       else "single_step") == "chunked"


def test_the_form_config_is_what_the_summary_reads(app):
    built, _store = app
    built.steering_var.set("policy")
    built.execution_var.set("chunked")
    built.ensemble_var.set(True)
    built.ensemble_decay_var.set("0.3")
    values = built._form_config()
    assert values["execution"] == "chunked"
    assert values["temporal_ensemble"] is True
    assert values["ensemble_decay"] == "0.3"
    assert "k_p" not in values, "pursuit gains are not part of a policy flight"


def test_announcing_a_flight_logs_the_block_the_diff_and_the_warnings(app):
    built, store = app
    save_prefs({"last_flight": snapshot({**_EV4, "ensemble_decay": 1.0})}, store)
    built._prefs = restorable(load_prefs(store), policy_exists=lambda _r: True)

    built._announce_flight({**_EV4, "dry_run": True})
    text = _log_text(built)
    assert HEADER in text and FOOTER in text
    assert "1.0 -> 0.3" in text                      # the ev4 confound
    assert "DRY RUN" in text
    # and the snapshot is stored for the NEXT flight's comparison
    assert load_prefs(store)["last_flight"]["ensemble_decay"] == 0.3


def test_the_pursuit_manifest_carries_the_settings_it_was_missing(app):
    """`pitch_sign` was passed to the loop and never recorded, so a flight
    flown with the sign flipped was indistinguishable afterwards."""
    import inspect

    src = inspect.getsource(LiveControlApp._on_start)
    for key in ("pitch_sign", "counts_per_degree", "toggle_key",
                "record_on_arm", "recording", "steering"):
        assert f'"{key}"' in src, key


def test_the_policy_manifest_satisfies_its_own_audit(app):
    """Build the manifest exactly as `_on_start_policy` does and run the audit
    the worker runs, so a required key cannot go missing unnoticed."""
    import inspect
    import re

    src = inspect.getsource(LiveControlApp._on_start_policy)
    built_keys = set(re.findall(r'"(\w+)":', src))
    # the checkpoint-derived half is added in the worker
    worker_keys = {"horizon", "policy_kind", "perception"}
    missing = set(REQUIRED_POLICY_KEYS) - built_keys - worker_keys
    assert not missing, missing


def test_a_policy_flight_records_the_rules_CONFIG_not_just_that_it_ran(app):
    """`speed_rule: true` is not provenance. 2026-08-27: two flights either
    side of a `slow_rearm_s` change were separable only by file timestamp,
    and were recovered only because that particular knob is a pure function
    of recorded telemetry - which the next one will not be. The worker body
    is inspected as source because nothing here runs a policy flight."""
    import inspect

    src = inspect.getsource(LiveControlApp._on_start_policy)
    assert 'flight_extra["speed_config"]' in src
    # asdict, not a hand-listed subset that drifts when the config grows.
    assert "asdict(speed_controller.config)" in src


# ---------------------------------------------------------------------------
# 4. the speed test - a session with no model in it
# ---------------------------------------------------------------------------

def test_the_speed_test_button_follows_the_connection(app):
    """Same gate as Start: there is nothing to grab until Connect succeeds."""
    built, _store = app
    assert built.speed_btn.cget("state") == "disabled"
    built._handle("connected", (object(), None, "mss"))
    assert built.speed_btn.cget("state") == "normal"
    built._on_disconnect()
    assert built.speed_btn.cget("state") == "disabled"


def test_the_speed_test_loads_no_model_and_ends_the_session_cleanly(app, monkeypatch):
    """The mode's entire claim: telemetry in, ability keys out. Nothing that
    costs a GPU is built, nothing steers, and the session goes back to idle
    through the same state machine as a real flight - without asking for a
    review of a flight that was never recorded."""
    from pathlib import Path

    from mountnav.actuation import ui as ui_mod
    from mountnav.actuation.logging import LoggingActuator
    from mountnav.actuation.speed_control import SpeedController

    built, _store = app
    loaded: list[str] = []
    monkeypatch.setattr(ui_mod, "build_detector",
                        lambda *_a, **_k: loaded.append("detector"))
    monkeypatch.setattr(ui_mod, "load_policy",
                        lambda *_a, **_k: loaded.append("policy"))
    seen: dict = {}

    def fake_run(grabber, monitor, controller, actuator, **kw):
        seen.update(controller=controller, actuator=actuator, grabber=grabber)
        kw["on_status"]({"hz": 41.2, "armed": True, "speed": 12.5,
                         "grounded": False, "in_race": True,
                         "last_ability": "surge", "since_last_s": 2.0,
                         "counts": {"surge": 3}, "reason": "slow (12.5)"})

    monkeypatch.setattr(ui_mod, "run_speed_test", fake_run)
    built.dry_run_var.set(True)          # no /dev/uinput in a test
    built.grabber = object()
    built._last_record_dir = Path("data/episodes/some_earlier_flight")
    reviewed: list = []
    built._prompt_review = reviewed.append

    built._on_start_speed_test()
    built._session_thread.join(timeout=5.0)
    built._poll()                        # drain, on the UI thread
    built._poll()

    assert loaded == [], "the speed test must not build a detector or a policy"
    assert isinstance(seen["controller"], SpeedController)
    assert isinstance(seen["actuator"], LoggingActuator)
    assert built._session_thread is None
    assert built.speed_btn.cget("state") == "normal"
    assert built.start_btn.cget("state") == "normal"
    assert reviewed == [None], "nothing was recorded, so there is nothing to review"
    assert built._last_record_dir is None
    assert "NOT RECORDING" in built.log.get("1.0", "end")


def test_the_speed_test_records_through_the_same_record_field(app, monkeypatch):
    """The 'gen' button feeds one field, and every session reads it the same
    way (2026-08-27): with the rule active the human's flying IS the next
    generation's training data, so these flights record like any other."""
    from mountnav.actuation import ui as ui_mod

    built, _store = app
    seen: dict = {}

    def fake_run(grabber, monitor, controller, actuator, **kw):
        seen.update(kw, controller=controller)
        return {"n_frames": 12, "kind": "speed_test"}

    monkeypatch.setattr(ui_mod, "run_speed_test", fake_run)
    built.dry_run_var.set(True)
    built.grabber = object()
    built.record_dir_var.set("unit_test_speed_rule_recording")
    expected = ui_mod._record_dir_for("unit_test_speed_rule_recording")
    assert not expected.exists(), "the test name must not collide with a real episode"
    reviewed: list = []
    built._prompt_review = reviewed.append

    built._on_start_speed_test()
    built._session_thread.join(timeout=5.0)
    built._poll()
    built._poll()

    assert seen["record_dir"] == expected
    assert built._last_record_dir == expected
    extra = seen["record_manifest_extra"]
    assert extra["kind"] == "speed_test" and extra["dry_run"] is True
    assert extra["recording"] == str(expected)
    # The rule's own config is written by the SESSION from the controller it
    # was handed - the one place that cannot disagree with what flew.
    assert "speed_config" not in extra
    assert reviewed == [{"n_frames": 12, "kind": "speed_test"}]
    assert "NOT RECORDING" not in built.log.get("1.0", "end")


def test_the_speed_status_line_shows_the_rules_reason(app):
    """`SpeedController.state.reason` is the whole diagnostic value of the
    mode, so it has to reach the status line."""
    built, _store = app
    built._handle("speed_status",
                  {"hz": 41.2, "armed": True, "speed": 12.5, "grounded": True,
                   "in_race": True, "last_ability": "surge", "since_last_s": 2.0,
                   "counts": {"surge": 3, "ascent": 1}, "reason": "slow (12.5)"})
    text = built.status_label.cget("text")
    assert "41.2Hz" in text and "armed=True" in text
    assert "12.5" in text and "grounded=True" in text
    assert "surge 2.0s ago" in text and "ascent:1 surge:3" in text
    assert "slow (12.5)" in text


def test_the_speed_status_line_survives_telemetry_that_never_decoded(app):
    built, _store = app
    built._handle("speed_status",
                  {"hz": 0.0, "armed": False, "speed": None, "grounded": None,
                   "in_race": None, "last_ability": None, "since_last_s": None,
                   "counts": {}, "reason": "no telemetry"})
    text = built.status_label.cget("text")
    assert "n/a" in text and "none yet" in text and "no telemetry" in text


# ---------------------------------------------------------------------------
# plan registration of a live recording (2026-09-16)
# ---------------------------------------------------------------------------
# A policy flight used to land with no plan row: `next_run_hint` could not see
# it, the label view could only guess its course, and the name was typed by
# hand - which is how `g6_wildStalom_default_eval` lost its `1`.

class _PlanStub:
    """The real methods under test, bound to a stub with no Tk and no display."""
    _plan_fields = LiveControlApp._plan_fields
    _register_in_plan = LiveControlApp._register_in_plan

    def __init__(self, **fields):
        class _V:
            def __init__(self, v): self._v = v
            def get(self): return self._v
        self.course_var = _V(fields.get("course", ""))
        self.mount_var = _V(fields.get("mount", ""))
        self.mode_var = _V(fields.get("mode", "default"))
        self.section_var = _V(fields.get("section", "dagger"))
        self.regime_var = _V(fields.get("regime", ""))
        self.policy_weights_var = _V(fields.get("policy", "atlas/policies/g6_baseline"))
        self.logs: list[str] = []

    def _log(self, msg, error=False):
        self.logs.append(msg)


def _plan_file(tmp_path, rows):
    p = tmp_path / "course_plan.json"
    p.write_text(json.dumps(rows, indent=2) + "\n")
    return p


def test_no_course_means_no_plan_row(tmp_path, monkeypatch):
    """A scratch flight nobody wants registered stays unregistered."""
    plan = _plan_file(tmp_path, [])
    monkeypatch.setattr("mountnav.actuation.ui.DEFAULT_PLAN_PATH", plan)
    app = _PlanStub(course="")
    assert app._plan_fields() == {}
    app._register_in_plan("whatever")
    assert json.loads(plan.read_text()) == []


def test_a_recorded_flight_is_registered_with_its_regime(tmp_path, monkeypatch):
    plan = _plan_file(tmp_path, [{"course": "river_rapids", "run_hint": "g6_river_default_opt1"}])
    monkeypatch.setattr("mountnav.actuation.ui.DEFAULT_PLAN_PATH", plan)
    app = _PlanStub(course="River Rapids", mount="quilan", mode="default",
                    section="dagger", regime="correction")
    app._register_in_plan("g6_river_default_dag1")
    rows = json.loads(plan.read_text())
    assert len(rows) == 2
    row = rows[-1]
    assert row["run_hint"] == "g6_river_default_dag1"
    assert row["course"] == "River_Rapids"        # normalised, spaces out
    assert row["section"] == "dagger" and row["mode"] == "default"
    assert row["regime"] == "correction"
    assert row["policy"] == "g6_baseline"         # which model flew it


def test_registering_twice_does_not_duplicate_the_row(tmp_path, monkeypatch):
    plan = _plan_file(tmp_path, [])
    monkeypatch.setattr("mountnav.actuation.ui.DEFAULT_PLAN_PATH", plan)
    app = _PlanStub(course="river_rapids")
    app._register_in_plan("g6_river_default_dag1")
    app._register_in_plan("g6_river_default_dag1")
    assert len(json.loads(plan.read_text())) == 1


def test_a_broken_plan_never_loses_the_recording(tmp_path, monkeypatch):
    """The episode is already on disk; bookkeeping failure must not raise."""
    plan = tmp_path / "course_plan.json"
    plan.write_text("{ not json")
    monkeypatch.setattr("mountnav.actuation.ui.DEFAULT_PLAN_PATH", plan)
    app = _PlanStub(course="river_rapids")
    app._register_in_plan("g6_river_default_dag1")     # must not raise
    assert any("could not register" in m for m in app.logs)


def test_the_plan_row_keeps_keys_save_plan_would_drop(tmp_path, monkeypatch):
    """`plan.save_plan` rebuilds rows from `PlanEntry` and drops `regime` and
    `policy`. Appending raw JSON is why they survive."""
    from mountnav.recorder.plan import load_plan
    plan = _plan_file(tmp_path, [])
    monkeypatch.setattr("mountnav.actuation.ui.DEFAULT_PLAN_PATH", plan)
    _PlanStub(course="river_rapids", regime="failure")._register_in_plan("g6_river_default_dag2")
    assert json.loads(plan.read_text())[0]["regime"] == "failure"
    entry = load_plan(plan)[0]                    # still a valid PlanEntry
    assert entry.run_hint == "g6_river_default_dag2" and entry.section == "dagger"
