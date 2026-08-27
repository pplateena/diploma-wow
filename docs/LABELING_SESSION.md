# Labeling session — 2026-08-26

The commands, in order. Everything here is safe to run while policy training
holds the GPU: the targeted flow never constructs a detector.

## Why these frames

Every label before today came from `run1`-`run25`, clean human demonstrations.
Measured over 181,613 frames: the current ring is detected on **66.1%** of
clean-demo frames but only **46.5%** of policy-flight frames, and that ~20pp
gap survives *every* admission threshold — so it is the evidence that is
weaker, not the floor that is mis-set.

Two consequences:

1. The detectors have never been trained on the conditions they fail in. The
   label distribution **is** the detector training distribution.
2. The frozen failure metric cannot see the failure mode at all. Every number
   used to tune admission thresholds is computed on the easy distribution.

So the targets are the failures, not a timeline sample:

    blackout   inside a sustained blind run (>30 frames, NEITHER ring
               detected). 7% of gaps but 43% of all blind frames on policy
               flights, up to 4 seconds.
    marginal   the no-floor variant fires and the operating point does not —
               the evidence the threshold is actually deciding between.
    flicker    inside short 4-30 frame gaps, for contrast.

## 1. Generate the per-episode lists (already done)

63 episodes with no labels at all, 30 frames each, 1844 total. Frames are
spread >=25 apart — at 45Hz ten consecutive frames are near-duplicates, and
labelling them would inflate the count without adding information.

```bash
.venv/bin/python -u scripts/perception/label_targets.py \
  --groups policy dagger clean --only-unlabelled-episodes \
  --split-dir data/labels/hybrid/targets --max-per-episode 30
```

Re-running it is safe and picks up wherever labelling got to.

## 2. Run the session

```bash
scripts/label_session.sh
```

One window per episode. **Close the window when you finish its 30 frames and
the next episode opens automatically.** Policy flights come first (the failure
distribution), then dagger recordings, then the clean runs.

To stop: kill the script — or, to finish the window you are in and open no
more:

```bash
touch /tmp/mountnav-label-stop
```

Nothing else launches windows, so killing the loop is sufficient.

### Single episode by hand

```bash
.venv/bin/python scripts/label_view.py \
  --frames data/labels/hybrid/targets/ev2_facing_vakthros.json \
  --v2-variant density_lb050_p098_pk050_cur000_nex000 \
  --stage hybrid
```

## If a window takes forever to open

**Not a bug in the labeler.** Xwayland degrades over a session, shared across
every X client, and Tk's one-time widget realization is pure X round-trips —
measured 250x swing with no code change (112 ms vs 27,860 ms for the same
picker). Full record: `docs/UI_PERFORMANCE.md`, closed 2026-08-24.

Restarting `label_view` does NOT help; a fresh process inherits the slowness
because the accumulator is the X server. Reset it without logging out:

```bash
pkill Xwayland
```

GNOME respawns it. Only X11 clients die (Tk apps, PyCharm); Wayland-native
apps and the session survive.

Two notes for this session specifically:

- **No labels are lost.** Every box is written through `labels_io` as it is
  placed, not on window close.
- It kills the label window you are in, so `label_session.sh` sees that
  episode exit. If the window had been open longer than `MIN_SECONDS` (15s)
  the loop simply opens the next episode — and that one will be fast. If it
  had been open less, the loop aborts on its launch-failure guard; just start
  the session again, it is resumable.

## What matters while labelling

**Suggestions come from the NO-FLOOR detector, deliberately.** The targets are
frames where the operating point declined, so the operating point has nothing
to propose there — measured 0% coverage. The no-floor variant proposes on
~68% of them (blackout 59%, marginal 100%, flicker 64%).

Those proposals are **hypotheses to judge, not answers**: the no-floor
detector also fires on 42-47% of genuinely empty frames. "Is there really a
ring there" is exactly the judgement that produces the label we are missing.

**The one rule that decides whether this round is worth anything:**

| verdict | what it writes | when |
|---|---|---|
| **no rings here** | a real label with zero boxes | you looked, there is nothing |
| **skip** | "not answering" — excluded from everything | you genuinely cannot judge |

A blackout frame with no visible ring must be labelled **empty, not skipped**.
Empty is the evidence that tells us whether v2 is correctly declining or
wrongly blind — the entire question this round exists to answer, and the
frozen metric currently has only 153 empty frames out of 1158.

## 3. After labelling

```bash
.venv/bin/python -u scripts/label_stats.py                    # consistency review
.venv/bin/python -u scripts/perception/score.py               # metric, now over the failures
```

The metric re-scores with no GPU and no re-caching, because stage-2
observations are stored raw. Retraining the detectors on the enlarged label
set is the step after that, and it is the natural point to re-split the
holdout.
