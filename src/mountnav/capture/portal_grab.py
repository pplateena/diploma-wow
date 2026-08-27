"""PipeWire/xdg-desktop-portal capture backend (GNOME Wayland).

Why this exists: GNOME 49 removed the Xorg session entirely, and GNOME Wayland
deliberately blocks the raw X11 screenshot path `mss` relies on (confirmed
empirically here: mss returns pure black frames — see PROJECT.md §7 V5). The
sanctioned Wayland replacement is the ScreenCast portal, which streams frames
over PipeWire after the user picks a window/monitor in a system dialog.

Everything this needs (python3-gobject, libportal, pipewire-gstreamer) is
already part of a stock GNOME install — GNOME Shell's own screen recorder uses
the same stack. No system packages are installed for this; the venv only needs
`--system-site-packages` so it can see them (pip cannot install PyGObject's
compiled bindings usefully on its own).

Design:
- A dedicated thread owns a GLib.MainLoop, which services both the portal's
  async D-Bus calls and the GStreamer bus/pipeline.
- The GStreamer appsink is configured `max-buffers=1 drop=true sync=false` —
  latest-frame-wins, matching PROJECT.md D2 (the control thread must never
  block on a producer). grab() just reads a lock-protected slot.
- persist_mode=NONE (2026-08-24): the picker is answered every run and
  GNOME never offers "remember". The previous PERSISTENT behaviour answered it
  once, but a remembered *window* grant breaks on the next game launch (new
  window id -> restored session composites nothing -> black frames that look
  like a working connection).
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from time import perf_counter

import gi

gi.require_version("Xdp", "1.0")
gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gio, GLib, Gst, GstApp, Xdp  # noqa: E402

import numpy as np

log = logging.getLogger(__name__)

Gst.init(None)

_TOKEN_PATH = Path.home() / ".cache" / "mountnav" / "portal_restore_token"
_START_TIMEOUT_S = 120.0     # generous: waiting on the user to click the picker
_FIRST_FRAME_TIMEOUT_S = 10.0


class PortalError(RuntimeError):
    pass


class PortalGrabber:
    def __init__(self, cursor: bool = False) -> None:
        self._lock = threading.Lock()
        self._frame: np.ndarray | None = None
        self._t: float = 0.0
        self._caps_str: str | None = None
        self._first_frame = threading.Event()
        self._ready = threading.Event()
        self._error: BaseException | None = None

        self._session: Xdp.Session | None = None
        self._pipeline: Gst.Pipeline | None = None
        self._loop = GLib.MainLoop()
        self._cursor_mode = Xdp.CursorMode.EMBEDDED if cursor else Xdp.CursorMode.HIDDEN

        self._thread = threading.Thread(target=self._run, daemon=True, name="mountnav-portal")
        self._thread.start()

        if not self._ready.wait(_START_TIMEOUT_S):
            self.close()
            raise PortalError(
                f"portal session did not become ready within {_START_TIMEOUT_S}s "
                "(did the picker dialog get dismissed without a selection?)"
            )
        if self._error is not None:
            raise PortalError("portal capture setup failed") from self._error

    # -- background thread: owns the GLib main loop -------------------------

    def _run(self) -> None:
        try:
            portal = Xdp.Portal.new()
            portal.create_screencast_session(
                outputs=Xdp.OutputType.MONITOR | Xdp.OutputType.WINDOW,
                flags=Xdp.ScreencastFlags.NONE,
                cursor_mode=self._cursor_mode,
                # NO_PERSIST since 2026-08-24 (user request). PERSISTENT made
                # GNOME offer "remember", and a remembered grant to a *window*
                # silently rots: WoW gets a new window id on every relaunch, so
                # the portal restores a session pointing at a window that no
                # longer exists - reported as "connected" while every frame is
                # black. A monitor grant would survive, but the picker cannot
                # enforce that choice, so the safe default is to ask each time.
                persist_mode=Xdp.PersistMode.NONE,
                restore_token=None,
                cancellable=None,
                callback=self._on_session_created,
            )
        except Exception as exc:  # noqa: BLE001 - surfaced to the constructor
            self._fail(exc)
            return

        self._loop.run()

    def _fail(self, exc: BaseException) -> None:
        self._error = exc
        log.error("portal capture failed: %s", exc)
        self._ready.set()
        self._first_frame.set()

    def _on_session_created(self, portal: Xdp.Portal, result: Gio.AsyncResult, _data=None) -> None:
        try:
            session = portal.create_screencast_session_finish(result)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return
        self._session = session
        session.start(None, None, self._on_session_started)

    def _on_session_started(self, session: Xdp.Session, result: Gio.AsyncResult, _data=None) -> None:
        try:
            ok = session.start_finish(result)
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return
        if not ok:
            self._fail(PortalError("user declined the screen-capture picker"))
            return

        # nothing to persist under PersistMode.NONE; a stale token file from an
        # earlier PERSISTENT run is removed so it cannot be resurrected
        if _TOKEN_PATH.exists():
            _TOKEN_PATH.unlink()

        try:
            streams = session.get_streams().unpack()
            if not streams:
                raise PortalError("portal returned no streams")
            node_id = streams[0][0]
            fd = session.open_pipewire_remote()
        except Exception as exc:  # noqa: BLE001
            self._fail(exc)
            return

        self._start_pipeline(fd, node_id)

    def _start_pipeline(self, fd: int, node_id: int) -> None:
        pipeline_desc = (
            f"pipewiresrc fd={fd} path={node_id} do-timestamp=true ! "
            "videoconvert ! video/x-raw,format=RGB ! "
            "appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false"
        )
        try:
            pipeline = Gst.parse_launch(pipeline_desc)
        except GLib.Error as exc:
            self._fail(exc)
            return

        sink = pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_new_sample)

        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._on_bus_error)

        self._pipeline = pipeline
        pipeline.set_state(Gst.State.PLAYING)
        self._ready.set()   # session + pipeline constructed; frames may lag slightly

    def _on_bus_error(self, _bus, message: Gst.Message) -> None:
        err, debug = message.parse_error()
        self._fail(PortalError(f"{err}: {debug}"))

    def _on_new_sample(self, sink: GstApp.AppSink) -> Gst.FlowReturn:
        t = perf_counter()
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.ERROR

        buf = sample.get_buffer()
        full_caps = sample.get_caps()
        caps = full_caps.get_structure(0)
        w, h = caps.get_value("width"), caps.get_value("height")
        if self._caps_str is None:
            self._caps_str = full_caps.to_string()

        ok, mapinfo = buf.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.FlowReturn.ERROR
        try:
            frame = np.frombuffer(mapinfo.data, dtype=np.uint8)[: h * w * 3].reshape(h, w, 3).copy()
        finally:
            buf.unmap(mapinfo)

        with self._lock:
            self._frame = frame
            self._t = t
        self._first_frame.set()
        return Gst.FlowReturn.OK

    # -- public Grabber protocol ---------------------------------------------

    def grab(self) -> tuple[np.ndarray, float]:
        if not self._first_frame.is_set():
            if not self._first_frame.wait(_FIRST_FRAME_TIMEOUT_S):
                if self._error is not None:
                    raise PortalError("portal capture failed") from self._error
                raise PortalError(
                    f"no frame arrived within {_FIRST_FRAME_TIMEOUT_S}s of pipeline start"
                )
        with self._lock:
            if self._frame is None:
                raise PortalError("grab() called but no frame is available yet")
            return self._frame, self._t

    def negotiated_caps(self) -> str | None:
        """GStreamer caps PipeWire actually negotiated (includes its offered
        framerate) — authoritative evidence of whether a rate ceiling comes
        from the compositor/source, as opposed to anything in this pipeline."""
        return self._caps_str

    def close(self) -> None:
        if self._pipeline is not None:
            self._pipeline.set_state(Gst.State.NULL)
        if self._session is not None:
            self._session.close()
        self._loop.quit()
        self._thread.join(timeout=5.0)
