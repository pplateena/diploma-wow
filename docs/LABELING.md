# Labeling guide — `hybrid` stage

The rules for building `data/labels/hybrid/ring_bboxes.json`, and the
reasoning behind each one. Written 2026-08-23, before the first label, so
that label 1 and label 200 mean the same thing.

Read the **Quick reference** to work. Read **Why** when a frame doesn't
obviously fit — the reasoning is what tells you which way to break a tie,
and re-deriving it in the moment is how a label set drifts.

> **Status:** built and working as described (2026-08-23), in both the
> random-batch screen and the timeline screen.

---

## Quick reference

| action | binding | notes |
|---|---|---|
| box a **current** checkpoint | LMB, two opposite corners | at most one per frame |
| box a **next** checkpoint | RMB, two opposite corners | usually at most one visible |
| no ring visible at all | `n` | explicit negative — real training signal |
| skip this frame | `s` | **not** a negative — see below |
| undo | `u` / backspace | peels back one step — works inside the prompt too (see below) |
| show/hide boxes | `Tab` (or the checkbox) | to re-check a frame without the overlay in the way |
| proposal decisions | `a` accept · `f` accept as other class · `d` decline · `x` dismiss all | model assist; see below |
| next frame *(batch screen)* | `space` / `→` | refuses while the frame has no label at all |
| discard a box mid-prompt | `Esc` | throws the box away rather than saving it unclassified |

After each box a **modal prompt** takes the two classes — it blocks until
answered, so a box can never land unclassified:

| axis A — occlusion | key | | axis B — traversability (parked, see below) | key |
|---|---|---|---|---|
| `clear` | `1` | | `open` | `q` |
| `soft` | `2` | | `partial` | `w` |
| `solid` | `3` | | `blocked` | `e` |
| `ring` | `4` | | `unsure` | `r` |
| `self` | `5` | | | |

`Enter` accepts the common case (`clear` + `open`) in one press — and after
you have picked an occlusion, `Enter` fills in only what is left. Axis B is
asked for **current** boxes only. A key for the wrong axis is ignored rather
than written to the one being asked.

**The box stays on screen while you classify it**, and its halves tint as
you answer — so the classes are chosen while looking at what they describe,
not from memory. **Left half = occlusion, right half = traversability:**

| occlusion | tint | | traversability | tint |
|---|---|---|---|---|
| `clear` | blue | | `open` | green |
| `soft` | blue-purple | | `partial` | yellow |
| `solid` | purple | | `blocked` | red |
| `ring` | orange | | `unsure` | grey |
| `self` | green | | | |

`clear → soft → solid` runs blue → purple as a severity ramp; `self` and
`ring` sit off it because they are *kinds* of occluder, not degrees of one.
An unclassified box has no tint, so "not answered yet" never looks like an
answer. `next` boxes have no traversability, so their occlusion tint spans
the whole box.

Each box also carries a small caption above it — `soft-open`, or just
`clear` for a `next` box — in the same style as the detector's confidence
readout. The tints are faster to scan, but two adjacent hues are easy to
confuse, and the caption is what makes a screenshot of a labelled frame
quotable. It flips inside the box when the box is flush with the top of the
frame, which happens constantly while climbing.

**Undo works one answer at a time, everywhere.** Inside the prompt: `u`
steps from the traversability question back to the occlusion question
(dropping the tint with it), and from the occlusion question it discards
the box. Outside the prompt it peels back pending corner → last box on this
frame → the whole frame.

**Frames do not auto-advance.** A frame may carry a `current` *and* a
`next`, so advancing on the first box would make the second unreachable.
Press `space` when the frame is done; it refuses on a frame with no record,
so a 200-frame batch cannot quietly come back with 180.

**The extent rule, in one line:** box the pixels where you can see ring
material.

---

## What you are labeling

Two classes:

- **`current`** — the checkpoint to fly through now. **At most one per
  frame.**
- **`next`** — the following checkpoint, when visible. **At most one per
  frame** too, so a frame holds two boxes at most. In practice only one
  `next` is visible at a time, so don't go hunting.

Re-drawing a class **replaces that class's box** and leaves the other one
alone, so a mis-drawn box is corrected by drawing it again rather than by
undoing (2026-08-26: `next` used to stack, and a frame quietly accumulated
two or three of them while looking like it had been labelled once).

The class comes from *which mouse button you drew with*, not from a mode
you have to remember. There is no "which class am I in" state to get wrong.

A frame with `n` pressed records an empty box list. That is an explicit
"no ring visible" negative and is genuinely useful training data. A frame
you never touched has no record at all. **These are not the same thing** —
the code distinguishes them (`labels_io.has_label`), and so should you.

---

## Skipping a frame (`s`)

`s` passes over a frame without asserting anything about it. It is **not**
the same as `n`, and the difference matters more than it looks:

- `n` says *"I looked and there is no ring here"* — real training signal.
- `s` says *"there IS something here and I am not labelling it yet"*.

Conflating them would teach the detector that a frame full of rings contains
none, which is the worst label the set could hold. Skipped frames are
excluded from every training consumer, stay out of the sampling pool so they
are not re-served, and remain findable (`review labels` → class `skipped`)
for the day the question is settled.

**The case it was built for:** the multi-active-ring race mode, where every
checkpoint is live at once and all of them render gold. Calling one of them
`current` and the rest `next` would encode *your route choice* — something
the pixels do not contain — and would teach the detector that gold rings are
sometimes `next`, contradicting the one strong visual cue the two-class split
has. Skip those frames; the question is parked, not answered.

## Box extent: visible material only

> Box the pixels where you can see ring material.

Not the ring's inferred full circle. If half of it is behind a rock, the
box covers the visible half.

The same single rule produces every case below — there is no separate
"mostly visible" versus "barely visible" judgement to make.

### Example 1 — see-through occluder, silhouette readable throughout

![soft occlusion, full silhouette](labeling_examples/ex1_soft_full_silhouette.png)

Foliage across the ring, but rim is visible through the gaps all the way
around. You can see ring material across the whole silhouette, so the box
is the whole silhouette.

`current` · occlusion `soft` · traversability `open`

### Example 2 — same occluder, only a fragment readable

![soft occlusion, fragment only](labeling_examples/ex2_soft_fragment.png)

Also foliage, but here ring material is only readable in one strip. Box the
strip. **Same rule as Example 1, different answer** — because the rule is
about visible pixels, not about how much of the ring you believe is there.

`current` · occlusion `soft` · traversability `open` or `unsure`

### Example 3 — solid occluder, part clearly visible

![solid occlusion, partial](labeling_examples/ex3_solid_partial.png)

Blocked, but an arc is clearly visible. Box the arc.

`current` · occlusion `solid` · traversability `partial`

### Example 4 — current and next in one frame

![current and next](labeling_examples/ex4_current_and_next.png)

Two rings, each boxed to its own visible extent. The near one is `current`
(gold), the far one `next` (blue). They overlap, which is what `ring`
occlusion means.

`current` occlusion `ring` · `next` occlusion `clear`

---

## Axis A — occlusion (both classes, always)

What sits between the camera and the ring. **Dominant occluder wins** when
several apply.

| value | what it is |
|---|---|
| `clear` | nothing in front |
| `soft` | see-through occluder — foliage, mist, spell/particle effects |
| `solid` | opaque world geometry — terrain, rock, structures |
| `ring` | another checkpoint ring |
| `self` | your own mount |

Two of these are easy to confuse and must not be:

- `soft` vs `solid` — the question is **not** how much is hidden, it is
  whether the occluder would stop you flying. Leaves would not. Rock would.
- `self` vs `solid` — your mount is opaque like rock, but it moves with you
  and blocks nothing. It is the one occluder that is opaque yet harmless.

### When your mount and the world both occlude (2026-08-23)

This happens often enough to need a rule, and without one it produces a
false conflict — the mount says "traversable", the terrain says "blocked".

- **Occlusion: prefer the world occluder.** `self` is for when your mount is
  the *only* thing in the way. Your mount's position is a transient artifact
  of where the camera happens to be and will be elsewhere in 100ms; terrain
  is a fact about the world, and the persistent one is what a detector
  should learn from.
- **Traversability: judge as if your mount weren't there.** `self` exists as
  its own class precisely because it never blocks flight, so it can never
  make a ring less traversable. Mount plus terrain means the terrain alone
  decides — `partial` or `blocked` as the terrain implies.

There is no conflict to resolve: only one of the two occluders is ever a
candidate for blocking a line. (`unsure` stays for cases you genuinely
cannot read — it is not the answer to *this* one.)

---

## Axis B — traversability (`current` only)

> ### ⚠ Axis B is PARKED — out of scope as of 2026-09-02
>
> **Nothing downstream consumes it.** Traced end to end on 2026-09-02:
>
> - `prepare_yolo_dataset.py` uses **only** `cls` + bbox. Both label axes are
>   discarded before training.
> - The 18-column policy vector is detection geometry and recency
>   (`features_v2.WITH_PASSAGE`). **No condition feature of any kind.**
> - `Perception.traversability` is a schema field that **every** detector sets
>   to `None`; `fallback.py` only passes the `None` through.
> - The sole consumers are `perception/condition.py`, `hybrid/train_condition.py`
>   and `hybrid/sweep_condition.py`. `condition` is imported by nothing in
>   `policy/`, `loop/`, `actuation/` or `detector_config.py` — **it is not in
>   the online path.** One checkpoint exists,
>   `data/models/hybrid/heads/condition.pt`.
>
> The project recorded this itself around 2026-08-23: *"the condition predictor
> stops gaining training data while this is on. Correct trade while detector
> precision is the bottleneck, but axis B is parked rather than progressing."*
>
> **The owner's call, 2026-09-02:** *"trav ocl might be a possible pivot for the
> project later, but currently entirely besides the goal. I leave it aside of
> current scope, because it doesn't seem to be that useful at the end, and is
> very hard and time taxing to do."*
>
> **So: do not re-invest in axis B, and do not treat the parked state as a gap
> to be closed.** It is a deliberate pivot option held in reserve. The section
> below is kept because the labels already collected use this vocabulary and
> must stay readable — not because the question is being asked going forward.
>
> Axis A (occlusion) is **not** parked: it still drives `label_stats.py` quality
> review, even though it too is dropped before YOLO training.

Whether a line exists through the opening **from this viewpoint**.

| value | meaning |
|---|---|
| `open` | the hole is clear, you could fly it as-is |
| `partial` | part of the opening is blocked; a line exists but is constrained |
| `blocked` | no viable line from here |
| `unsure` | genuinely cannot tell from this frame |

Use `unsure` freely. It is what keeps the other three trustworthy — a
guessed `open` is indistinguishable from a measured one later.

**Not asked for `next` boxes.** You are not flying at that ring yet; by the
time you arrive, your altitude, angle and the geometry have all changed, so
any answer would be a guess recorded as a measurement.

---

## `edge` — derived, never labeled

A box within ~20px of a frame border is flagged near-edge **automatically,
at analysis time**, from the box geometry and the frame size. Nothing to
press, nothing stored.

It means *near the border*, not *truncated by it* — telling those apart
reliably by eye is harder than it looks, so the flag deliberately measures
only the thing that can be measured. Read it as a stratification variable,
never as "this ring was cut off".

Deriving rather than storing keeps the 20px a knob you can sweep later
("where does recall actually fall off?") instead of a frozen guess.

---

## Rings too small to label

**Skip a ring you cannot read as a ring** — a bright speck several gates
away is noise for navigation.

Know what that does: **an unlabeled region of a labeled image is a negative,
not a neutral.** YOLO treats everything you didn't box as background, so
skipping small rings actively teaches the detector to ignore distant ones.

That is the intended effect here — suppressing distant specks should reduce
multi-ring confusion, a known live failure. But it means "recall on distant
rings" will be measured against a ground truth that excludes them, and that
number will look better than reality. Don't quote it without this caveat.

---

## Choosing what to label next

The picker's `section mix` draw does three things, all aimed at spreading
coverage rather than accumulating it in the same places:

- **Least-covered episodes get more frames.** Allocation is inversely
  proportional to existing label *density* (labels per frame), not equal
  shares — so an under-covered run catches up in one batch instead of ten.
  Density rather than count because a 4000-frame run needs more labels than
  a 1600-frame one to reach the same coverage.
- **Frames come from the least-labelled part of each timeline.** Each
  episode is split into 20 spans and the emptiest are served first, so
  re-running the labeller moves through the run instead of re-serving its
  opening.
- **Section percentages are editable** next to the toggle, and any episode
  can be unticked to leave the draw entirely. Exclusions persist when you
  leave and come back.

**`validation frames only`** flips the draw to target the holdout episodes
*instead of* avoiding them. That is the only way to build a validation set,
and until one exists no detector or policy number in this project means
anything — every judgement has to be made live.

## What gets labeled: sampling and holdouts

The batch is drawn by the picker's **section mix** toggle, from the
`course_plan.json` sections:

| section | share | why |
|---|---|---|
| `dirty` | 70% | largest scene variety, unusual attitudes — the coverage detection needs |
| `optimal` | 15% | fast pace, camera locked on target; narrow but real |
| `clean` | 15% | what the policy trains on; the detector must not be blind to it |

`control` is excluded (holdout material, to be re-recorded).

Holdout episodes — `run20` (dirty), `run4` (optimal), `run22` (clean) —
are declared in `data/stages.json`.

**Correction (2026-08-23): holdout episodes DO need labels.** That is the
only way recall on them can be measured. What must not happen is *training*
on them, and that is the dataset-prep split's job — `prepare_yolo_dataset.py`
already routes holdout episodes into `val`. The training batch excludes them
(`sample_by_section`), so a **separate val batch** has to be drawn from the
holdout episodes; `scripts/label_stats.py` warns when there are none.

`run22` is deliberately both the detection and the policy holdout. Any
other choice would evaluate the policy through a detector that had
memorised those exact frames — holding out half the pipeline and calling it
a holdout.

---

## Why these choices

**Why visible-only extent.** A detector cannot see the occluded part, so
asking it to regress the full ring is asking it to hallucinate, and the loss
punishes it for guessing wrong about something invisible.

The cost, accepted with eyes open: **the box centre stops being the ring
centre.** In Example 3 the visible arc is off to one side. That lands
differently on each consumer:

- *The policy is fine.* It never sees ground truth — it consumes cached
  detector output and learns "when detection looks like this, the human did
  that". A systematic offset is learnable **as long as it is consistent**,
  which is the real reason the extent rule has to be mechanical rather than
  a judgement call.
- *Pure pursuit is mildly harmed* — it assumes the target is the ring
  centre. Less relevant now the policy is the direction.
- *Position error changes meaning.* The `mvp` set's "27.5px mean position
  error" is **not** comparable to the same metric here. Do not put both in
  one table.

Related: for flying, what matters is the centre of the hole you can pass
through, not the centroid of visible rim. That is also why visible boxes
should not be "corrected" back toward inferred ring centres — that would
aim at geometry you cannot reach.

**Why two axes instead of one list.** Occlusion type and traversability are
independent. Foliage blocks vision but not flight; rock blocks both; your
mount blocks vision and nothing else. Flattened into one list you get a
combinatorial mess that gets picked inconsistently by label 150. Kept apart,
each is a fast, consistent call, and either can be sliced independently.

**What the cross product buys.** The informative cells answer questions the
current aggregate metrics cannot:

- **`soft`/`ring`/`self` × `open` — vision hard, flight easy.** The pure
  perception-failure set: a ring dropped for no good reason. Detector recall
  on this slice is the number most likely to predict live sustain loss —
  the thing the aggregate per-frame table has now failed to predict three
  separate times.
- **`clear` × `partial`/`blocked` — vision easy, flight hard.** Tests
  whether the policy learned anything beyond flying at whatever is detected.
- **`ring` × `open`.** Directly measures whether two-class detection fixed
  multi-ring confusion.
- **`solid` × `blocked`.** The reposition/abort set.
- **`clear` × `open`.** The easy majority; the control group.

**Why `unsure` exists.** An absent label is honest; a guessed label is
indistinguishable from a real one downstream and quietly corrupts every
count built on it.

---

## What this scheme deliberately does not capture

**Occlusion severity.** Examples 1 and 2 land in the *same* cell — both
`soft` + `open` — despite looking nothing alike.

Skipped on purpose. Severity is partly recoverable after the fact from box
size, since the extent rule already makes Example 1 large and Example 2
small, and a third mandatory field on ~300 boxes costs more than it buys
right now. If per-class analysis later shows `soft × open` is bimodal —
which Examples 1 vs 2 predict it will be — add severity in the next stage,
with evidence behind it instead of a guess.

Naming the gap beats pretending the scheme is complete.

---

## Model-assisted labeling

With `label assist` ticked in the picker, the stage's current YOLO runs on
each frame and its proposals are reviewed **one at a time**.

**The flow is: decide every proposal → screen clears → add anything missing
by hand → advance.**

While a decision is pending, **only that one proposal is on screen** — no
ground truth, no other proposals. That isolation is the whole point: with
everything drawn at once there is no way to tell which box a keypress
applies to.

| key | does |
|---|---|
| `a` | accept it as the class it predicted |
| `f` | accept it as the **other** class — right place, wrong class |
| `d` | decline it and move to the next proposal |
| `x` | dismiss all remaining proposals and go straight to manual |

An accepted proposal becomes a box **and then goes through the ordinary
class prompt** — so nothing enters the label file that you did not accept
and classify by hand. Occlusion and traversability are still entirely your
calls; the model only saves the two corner clicks.

Once the queue is empty the proposals disappear and your saved boxes come
back, so what is on screen is always exactly the thing you are working on.
Drawing a box by hand, or pressing `n`/`s`, also ends the review — you have
answered the frame yourself.

Assist is off automatically when the stage has no trained YOLO, and the
checkbox turns it off any time. Proposals are never written anywhere.

**It is a labour saver, not an oracle.** If the model's box is wrong, draw
your own — a proposal you accept out of laziness is a wrong label that also
teaches the next model to be wrong the same way, which is the one failure
mode assisted labeling has that hand labeling does not.

## Deferring the classes (`skip class prompt`)

Ticking it in the picker turns off the class prompt entirely. A drawn box —
or an accepted proposal — saves immediately with **no** occlusion and **no**
traversability. Two clicks per box, or one keypress for a proposal.

They are recorded as **unset**, never defaulted. Writing `clear` for a box
nobody looked at would be a wrong label, and a wrong label is worse than a
missing one — it teaches something false and it is indistinguishable from a
real answer later.

Deferred boxes stay findable: `review labels` has an `unset` value on both
the occlusion and traversability rows, and `label_stats` reports the counts.
So filling them in later is a filter query, not archaeology.

**The trade this makes:** the condition predictor (occlusion/traversability
from pixels) stops gaining training data while this is on. That is the right
call when detector precision is the bottleneck — but it means axis B work is
parked, not progressing.

## Re-reviewing what you already labeled

`review labels` in the picker pulls up every frame matching a filter and
walks them through the same labeling screen, so a rule that changes
mid-session can be applied backwards instead of leaving a seam in the data.

Filter on class, occlusion, traversability, `edge` proximity, or episode
name; all-unchecked on a row means no constraint there. A frame matches if
**any one of its boxes** satisfies the box-level conditions — filtering for
`solid` finds frames *containing* a solid box, not frames where everything
is solid.

It is the same editor, not a second one, so anything you can do while
labeling you can do while reviewing.

*First use: after the mount rule above was added, `occl = self` pulled up
the 12 existing `self` boxes to re-check which also had terrain in the way.*

## Process: 30 first, then review

**Label ~30 frames, then stop and review them before doing the rest.**

The extent rule and the class boundaries feel obvious until they've met
twenty real frames, and there will be some you'd have called differently on
a different day. Those are cheap to fix at 30 and expensive at 200 — and
inconsistency accumulated exactly this way is why the `mvp` label set is
hard to trust now.

Things to check at 30:

- Does `self` earn its own class? Judge by **share, not count** — at 30
  frames an absolute threshold misjudges badly. Under ~5% of boxes, fold it
  into `soft` (group by consequence, since consequence is what the axis
  measures). *Answered at 41 frames: 21%, keep it.*
- Is the `soft` / `solid` split falling out cleanly, or are there frames
  where you hesitated?
- How often is `unsure` being used? Very often means axis B may not be
  answerable as framed; never means it probably isn't being used honestly.
- Is the ~20px `edge` proximity flagging roughly the frames you'd expect?
