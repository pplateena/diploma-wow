#!/usr/bin/env bash
# Works around WoW/Proton's "Fullscreen (Windowed)" mode getting maximized to
# GNOME's work area (screen minus the top bar) instead of the full screen on
# launch, via Faugus + XWayland. WoW's Config.wtf only stores `GxMaximize "1"`
# - no explicit resolution - so it relies on the WM's maximize behaviour,
# which by EWMH spec respects panel reservations. Requesting the WM's real
# `_NET_WM_STATE_FULLSCREEN` state instead (which ignores panels) fixes it;
# re-picking the resolution in-game does this implicitly, this script does it
# directly via wmctrl. Needs: sudo dnf install wmctrl
#
# Usage: launched via Faugus's "bnet" entry, Battle.net itself is the
# process Exec starts - WoW.exe only appears once you click Play inside it,
# so start this whenever, before or after that. It just waits for the
# window to exist. e.g. start it right after launching bnet from Faugus:
#   scripts/diagnostics/force_wow_fullscreen.sh &
set -euo pipefail

TITLE_PATTERN='World of Warcraft'
TIMEOUT_S=600
POLL_S=2

if ! command -v wmctrl >/dev/null 2>&1; then
    echo "wmctrl not found - install it: sudo dnf install wmctrl" >&2
    exit 1
fi

echo "Waiting up to ${TIMEOUT_S}s for a '${TITLE_PATTERN}' window..."
elapsed=0
while (( elapsed < TIMEOUT_S )); do
    if wmctrl -l | grep -qi "$TITLE_PATTERN"; then
        wmctrl -r "$TITLE_PATTERN" -b add,fullscreen
        echo "Forced '${TITLE_PATTERN}' to true fullscreen."
        exit 0
    fi
    sleep "$POLL_S"
    elapsed=$(( elapsed + POLL_S ))
done

echo "Timed out waiting for '${TITLE_PATTERN}' window - did WoW launch?" >&2
exit 1
