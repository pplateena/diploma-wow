#!/bin/bash
# Walk a directory of per-episode target lists, one label_view window at a time.
#
#   scripts/label_session.sh                       # every list in the default dir
#   scripts/label_session.sh data/labels/hybrid/targets
#   STOP=1 touch /tmp/mountnav-label-stop          # finish current, open no more
#
# Each window BLOCKS until you close it, so closing one opens the next. Kill
# this script (or /tasks in Claude Code) and no further windows open — the
# loop is the only thing launching them.
#
# Three safety properties, in order of how likely they are to matter:
#
# 1. **A too-fast exit aborts the run.** If a window closes in under
#    MIN_SECONDS the loop stops instead of marching through all 63 episodes.
#    That is what a missing DISPLAY, a Tk import error or a bad list looks
#    like, and without this guard it looks like "labelling finished instantly".
# 2. **Already-labelled lists are skipped**, so the session is resumable and
#    re-running it is safe. Checked BEFORE launching, because label_view
#    falls back to the picker when a list has nothing left — which would
#    silently drop you out of the targeted flow.
# 3. **No detector is ever built.** `--frames` bypasses the picker, so the
#    live YOLO assist cannot be switched on. That matters while training is
#    running: four shells hold ~6.6 GB of the 3070's 8 GB.
set -u
cd "$(dirname "$0")/.."

DIR="${1:-data/labels/hybrid/targets}"
LABELS="${LABELS:-data/labels/hybrid/ring_bboxes.json}"
STAGE="${STAGE:-hybrid}"
# suggestions come from the NO-FLOOR variant on purpose: the targets are the
# frames where the operating point declined, so the operating point has
# nothing to propose there (measured 2026-08-26: 0% coverage). The no-floor
# set proposes on ~68% of them, and its proposals are hypotheses to judge —
# it also fires on 42-47% of genuinely empty frames.
VARIANT="${VARIANT:-density_lb050_p098_pk050_cur000_nex000}"
STOPFILE="${STOPFILE:-/tmp/mountnav-label-stop}"
MIN_SECONDS="${MIN_SECONDS:-15}"

remaining () {   # frames in a list that still have no label
  .venv/bin/python - "$1" "$LABELS" <<'PY' 2>/dev/null || echo -1
import sys
from pathlib import Path
from mountnav.viewer.frame_list import load_frame_list, annotate, NEW
from mountnav.viewer.labels_io import load_labels
fl = load_frame_list(sys.argv[1])
labels = load_labels(Path(sys.argv[2]))
print(sum(1 for _, _, s in annotate(fl.frames, labels) if s == NEW))
PY
}

rm -f "$STOPFILE"
# policy flights first (the failure distribution), then dagger, then clean runs
LISTS=$( { ls "$DIR"/*.json 2>/dev/null | grep -vE '/(run[0-9]*|run_control|dag_)[^/]*\.json$'
           ls "$DIR"/*.json 2>/dev/null | grep -E '/dag_[^/]*\.json$'
           ls "$DIR"/*.json 2>/dev/null | grep -E '/(run[0-9]*|run_control)[^/]*\.json$'; } )
TOTAL=$(echo "$LISTS" | grep -c . )

heartbeat () { local t0=$SECONDS; while true; do sleep 300
  echo "[HB $(date +%H:%M:%S)] labelling session alive - $(( (SECONDS-t0)/60 ))m elapsed"
done; }
heartbeat & HB=$!
trap 'kill $HB 2>/dev/null' EXIT

echo "START label-session $(date +%F' '%T)  $TOTAL lists in $DIR"
echo "  suggestions from: $VARIANT"
echo "  stop cleanly with: touch $STOPFILE"
i=0; done_eps=0
for f in $LISTS; do
  i=$((i+1))
  ep=$(basename "$f" .json)
  if [ -f "$STOPFILE" ]; then
    echo "STOP file present - opening no more windows"; break
  fi
  n=$(remaining "$f")
  if [ "$n" = "-1" ]; then
    echo "  [$i/$TOTAL] $ep: could not read list - ABORTING"; break
  fi
  if [ "$n" -eq 0 ]; then
    echo "  [$i/$TOTAL] $ep: already labelled, skipping"; continue
  fi
  echo "  [$i/$TOTAL] $ep: $n frames left - opening $(date +%T)"
  t0=$SECONDS
  .venv/bin/python scripts/label_view.py \
      --frames "$f" --v2-variant "$VARIANT" --stage "$STAGE"
  rc=$?
  dt=$((SECONDS-t0))
  after=$(remaining "$f")
  echo "  [$i/$TOTAL] $ep: closed after ${dt}s exit=$rc - $((n-after)) newly labelled"
  done_eps=$((done_eps+1))
  if [ "$dt" -lt "$MIN_SECONDS" ]; then
    echo "  window lived ${dt}s (< ${MIN_SECONDS}s) - that is a launch failure, "
    echo "  not a labelling session. ABORTING so this does not burn through"
    echo "  every remaining episode. Run the command by hand to see the error."
    break
  fi
done
echo "DONE label-session $(date +%F' '%T)  $done_eps episodes opened"
