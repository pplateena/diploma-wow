# perception_v2 — the contract

Written before any code. Everything built afterwards is checked against this.

## Why a rewrite rather than another fix

The selection algorithm does not live in `perception/`. It lives in
`policy/features.py` — `candidate_boxes`, `enforce`, `dedupe_boxes`,
`fuse_detection`, `fuse_consensus`, `head_slot` — roughly 150 lines of
perception logic inside the feature builder, operating on **cache-row dicts**
rather than on detector output.

Three consequences, all of which we have been paying for:

1. **Live and offline reach the decision by different code.** `policy/live.py`
   builds detectors and calls them; `features.py` re-derives the same
   decision from a cache row. Nothing guarantees they agree.
2. **The decision is not recorded.** The live loop writes `perception=None`
   (`live.py:334`, `live_chunked.py:419`), so no flight can be re-examined at
   the perception level. Every "why did it steer there" question has been
   answered by inference.
3. **No single owner.** `perception/fallback.py` implements a YOLO-else-head
   precedence, and `features.py` implements the same precedence again,
   separately. Changing one does not change the other.

That is the mechanism behind "small changes poison the route": there is no
route, there are two, and neither is inspectable.

## Stage contract

Four stages, each separately inspectable, each with its own type. A wrong
answer localises to one stage instead of being argued about across the whole
pipeline.

    1  Frame        raw image + telemetry, exactly what the detectors received
    2  Observation  raw detector output. Boxes and patch grids. NO fusion,
                    NO thresholding beyond what the model itself emits
    3  Decision     the selection, carrying every candidate it considered,
                    each candidate's score, and which rule chose the winner
    4  Detection    what leaves perception and enters the policy

Rules:

- Every stage is a frozen dataclass and is serialisable. `record.py` can dump
  all four for any frame, live or offline.
- Stage 2 → 3 is a **pure function** with no model, no I/O, no device. It can
  be re-run over stored Observations, which is what makes constant derivation
  cheap forever.
- Stage 4 is the only thing `policy/` may import. If the policy needs
  something from stage 2 or 3, it becomes part of stage 4 explicitly.

## Layout

    src/mountnav/perception_v2/
      __init__.py    public surface: Perceiver, Detection, PerceptionConfig
      config.py      EVERY constant, one frozen dataclass, each field carrying
                     its provenance (what measurement set it, on what data,
                     what its sensitivity is). No defaults in call signatures.
      types.py       Box, PatchGrid, Observation, Candidate, Decision, Detection
      observe.py     stage 1->2. YOLO boxes + one shared DINOv2 patch
                     extraction feeding N heads. Raw only.
      select.py      stage 2->3. Pure. The whole selection algorithm, in one
                     file, with no other job.
      emit.py        stage 3->4.
      record.py      serialise/deserialise all four stages.
      metric.py      the frozen failure metric (below).
      compat.py      adapter exposing a v2 Perceiver through the old
                     `Detector` protocol, so migration is incremental.

    scripts/perception/
      run.py         run v2 over an episode, write stage records
      score.py       frozen metric against labels
      derive.py      sweep a constant, print the curve, write the chosen value
                     back into config.py WITH its provenance line

## Access point, and what eats the result

**Entry point:** `perception_v2.Perceiver.perceive(frame) -> Detection`, with
`.last_observation` and `.last_decision` retained for inspection and
recording. One object, constructed from one `PerceptionConfig`.

**Consumers, and what changes for each:**

    policy/features.py   consumes Detection. All fusion code DELETED from here
                         (candidate_boxes, fuse_detection, fuse_consensus,
                         head_slot, the coherence/dedupe calls). This is the
                         load-bearing change: one owner for the decision.
    policy/live.py       holds a Perceiver; records Observation + Decision into
                         the episode so flights are re-examinable
    loop/replay_driver   same Perceiver, same records
    viewer/*             reads recorded Decisions instead of re-deriving
    scripts/hybrid/cache_detections.py
                         writes an Observation (stage 2, RAW) per frame

**The cache changes meaning, and this is the point.** Today it stores YOLO
boxes (raw) alongside the head's already-localised `[u, v, conf, scale]` — a
mix of stage 2 and stage 3, so a cached row can only ever be re-thresholded
upward. Storing stage 2 for both detectors means **any** selection rule or
threshold can be re-evaluated offline forever without re-caching. Patch grids
are 18x32=576 cells and extremely sparse (3 cells >= 0.5 on a typical frame),
so above-threshold cells cost ~6-60 numbers per frame per head.

## The frozen failure metric

Scored against `data/labels/hybrid/ring_bboxes.json` on three **disjoint**
frame sets, because pooling them is what hid detector precision until
2026-08-25:

    both classes labelled (405)   hit / wrong-ring / off-both / miss, per class
    current only          (591)   rate of inventing a `next` ring
    no rings labelled     (153)   rate of firing at all

**Unfreeze rule.** The metric is frozen, but it is not the arbiter of last
resort — twice now it has disagreed with live outcomes in opposite directions:
`no_next` scored 7th of 12 offline and won clearly live; `consensus` reduced
wrong-ring picks 33% on labels and was worse everywhere live. So:

- A change that improves the metric is a **candidate**, not a win.
- A change that worsens the metric is rejected unless a live flight
  contradicts it, and if one does, **the metric gets amended and the
  amendment is recorded** — the disagreement is data about the metric.
- The metric never silently changes. Any amendment is a dated entry naming
  the flight that forced it.

## Retire

Delete outright — measured dead or superseded:

    perception/fallback.py            the YOLO-else-head priority order. No
                                      evidence ever supported the ordering;
                                      the head is the ONLY source on 41% of
                                      `next` slots
    features.py fusion block          candidate_boxes / fuse_detection /
                                      fuse_consensus / head_slot -> select.py
    perception/coherence.py           replaced by select.py. Retire only after
                                      v2 matches or beats it on the frozen
                                      metric (its measured baseline: wrong-
                                      current 28% raw -> 17% with `area`)
    perception/baseline_cv.py         HsvRingDetector, mvp-era, not in the
                                      hybrid path
    dino_head.DinoRingDetector        centroid detector, mvp-era. KEEP the
                                      backbone, extract_patch_grid and
                                      localize_from_scores — those are real work

Constants deleted, not carried over:

    region_threshold        MEASURED TO DO NOTHING: 0.80 -> 0.98 changes hit
                            by 1.4pp and leaves every false-positive column
                            completely unchanged
    visible_p sigmoid       caps at 0.599 by construction, so the head loses
                            every confidence comparison. Carry the raw score
    rate_clip saturation    du/dv pinned at the clip on 19-24% of frames; a
                            ring SWITCH reads as maximum velocity. Replaced by
                            plausibility REJECTION (present=0), never a clip
    agree_uv, CONSENSUS_CONF  mine, dead with consensus
    gate_alpha              every non-zero value measured worse, twice

Constants that must be re-derived before entering config.py, each with a
recorded curve:

    yolo conf floor         monotone dial, no sweet spot: hit 70.1% @0.1 ->
                            22.8% @0.9, empty-frame firing 24.5% -> 4.2%
    dino score threshold    hit is FLAT 0.50->0.95 (77.7 -> 75.7) while empty
                            firing collapses 84.0 -> 53.3. Current default
                            0.96 is well short of where the curve stops being
                            generous; 0.98-0.99 looks better
    dedupe ios / area ratio  measured in boxes.py, but re-check under v2
    stickiness              measured in coherence.py, but re-check under v2
    age cap, facing hold    fill-ins, never measured

## Order of work

1. This document. Agreed before code.
2. `types.py` + `config.py` + `record.py` — the contract, no algorithm.
3. `observe.py` + cache v4 writing stage-2 Observations. Re-cache once.
4. `metric.py` + `scripts/perception/score.py`, reproducing the current
   fallback numbers exactly. **If v2 cannot reproduce today's behaviour, the
   port is wrong** — that is the regression gate before any improvement.
5. `derive.py`, and every constant gets its curve.
6. `select.py` — the new algorithm, scored against the frozen metric.
7. Cut `policy/features.py` over to `Detection`. Retire the list above.
