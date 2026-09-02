"""Suite-wide fixtures.

Two things live here, both about the cost of Tk (2026-08-27 test audit).

**`MOUNTNAV_TIMING` is off for the whole suite.** The UI screens force a
`update_idletasks()` pass purely so their layout cost is attributable in the
terminal (`viewer/timing.py`, `docs/deprecated/sessions/UI_PERFORMANCE.md`). Under XWayland that
one pass realizes every widget at ~20-95 ms each - measured 2026-08-27,
~3.3 s per `PickerScreen` construct+destroy. Nothing in the suite ever maps a
window, so realizing widgets nobody looks at buys the tests nothing at all.
Setting the variable here, before any `mountnav` import, is what reaches
`timing._ENABLED` (read at import time). It also stops the `[ui ...]` lines
from being interleaved into pytest's output.

**One Tcl interpreter for the session, one fresh `Toplevel` per test.** Five
test modules each had a byte-identical `root` fixture building and tearing
down its own `tk.Tk()`. A `Toplevel` gives a test the same thing a fresh root
did - its own widget tree, its own bind table, destroyed on the way out - so
isolation is unchanged, without paying for a new Tcl interpreter and X
connection per test.
"""
from __future__ import annotations

import os

# Before anything imports `mountnav.viewer.timing`, which reads it at import.
os.environ.setdefault("MOUNTNAV_TIMING", "0")

import pytest  # noqa: E402

#: Set to run the suite with every Tk-driven test skipped (e.g. while the
#: machine is recording the screen, or on a box with no display at all).
NO_GUI = bool(os.environ.get("MOUNTNAV_NO_GUI_TESTS"))


@pytest.fixture(scope="session")
def tk_interpreter():
    """The one Tcl/Tk interpreter the whole session shares.

    Withdrawn and never shown. Tests take a `Toplevel` off it rather than
    using it directly, so nothing a test binds, packs or destroys is visible
    to the next one.
    """
    tk = pytest.importorskip("tkinter")
    if NO_GUI:
        pytest.skip("MOUNTNAV_NO_GUI_TESTS is set")
    try:
        interp = tk.Tk()
    except tk.TclError as exc:                    # headless CI, no display
        pytest.skip(f"no display: {exc}")
    interp.withdraw()
    try:
        yield interp
    finally:
        try:
            interp.destroy()
        except tk.TclError:
            pass


@pytest.fixture
def root(tk_interpreter):
    """A withdrawn top-level window for one test.

    Stands in for what used to be a per-test `tk.Tk()`: a screen can be
    parented to it, keys can be bound on it, and it is destroyed afterwards.
    A test that destroys it itself is fine - the teardown tolerates it.
    """
    import tkinter as tk

    win = tk.Toplevel(tk_interpreter)
    win.withdraw()                                # before any event loop runs
    try:
        yield win
    finally:
        try:
            win.destroy()
        except tk.TclError:                       # the test destroyed it
            pass
