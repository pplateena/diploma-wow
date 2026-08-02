"""Backend selection shared by every script that needs a Grabber.

Kept separate from base.py so choosing a backend doesn't require importing
both capture backends (each pulls in its own heavy deps: gi/GStreamer for
portal, mss for X11) — see PROJECT.md D5.
"""
from __future__ import annotations


def make_grabber(backend: str, region: tuple[int, int, int, int] | None = None):
    if backend == "mss":
        from mountnav.capture.mss_grab import MssGrabber

        return MssGrabber(region=region)
    if backend == "portal":
        from mountnav.capture.portal_grab import PortalGrabber

        print("waiting for the screen-capture picker — pick the WoW window/monitor "
              "(this is a GNOME system dialog, may take a moment to appear) ...")
        return PortalGrabber()
    raise ValueError(f"unknown backend: {backend}")
