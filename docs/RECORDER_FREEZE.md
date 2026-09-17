# Recorder freeze — atlas stage

**Frozen 2026-09-08.** The episode format for the `atlas` stage, decided before
the first section was recorded rather than discovered after.

This is a freeze, not a proposal. Changing anything here invalidates every
atlas episode recorded under it, exactly as changing the telemetry strip layout
invalidates every episode ever recorded. If a change is genuinely needed, it
gets a new stage, not an edit.

> **Implementation status, audited 2026-09-17.** Not every section below is
> built. Read this before trusting that the code does what a section says.
>
> | § | rule | status |
> |---|---|---|
> | 1 | join on `game_time` | **implemented** for the training path (2026-09-10): detection rows carry `game_time` and the trainer joins on it. Sets emitted earlier still join on `seq`. |
> | 2 | explicit `frames_index` | **implemented on the read side** (2026-09-16). `scripts/prune_takeover_frames.py` writes `frames_index.json` when it prunes a DAgger episode; `recorder.writer.read_episode` binds rows to ticks through it by `game_time`, cross-checked against `frame_idx`, and returns tick-addressed `SparseFrames` - a tick with no stored frame raises `FrameNotStored` (a `KeyError`). The detection pass, frame cache, chunk extraction and trainer read through it (`tests/test_sparse_frames.py`). The label view (`viewer/timeline_screen.py`) does **not** yet handle `SparseFrames`. The **writer** still records dense. |
> | 3 | sparse takeover episodes | **after the fact only.** Recording is dense; sparseness is produced by pruning a finished DAgger episode (pad 10) or eval flight (pad 30) (keep takeover spans ± pad frames, byte-verified, sidecars untouched, manifest `frames_pruned`). Pruning in the writer itself is not built. |
> | 5 | raw frames as a staging tier | **overruled by the owner, 2026-09-10** — see §5. |

---

## Why a freeze at all

The previous format was never designed; it accumulated. Three failures came
directly out of that, and each one is what a rule below exists to prevent:

- **A rate computed against a positionally-implied denominator was wrong by
  14x.** Compaction rewrote `policy.jsonl` and `ticks.jsonl`, the 1:1
  line/`frame_idx` correspondence silently stopped holding, and
  `takeover_pct` read 26.44% against a true 1.84% on `g3_h4_rearm_wild`. It
  stood unnoticed until 2026-08-28.
- **1.27 TB accumulated** because nothing said when raw frames stop being
  needed.
- **A stage kept "so its numbers stay reproducible"** could not reproduce
  anything once the episodes it was measured on were deleted.

The common shape: something was true by convention, nothing enforced it, and it
stopped being true quietly.

---

## 1. The join anchor is `game_time`

**`game_time` binds frames to ticks. Never `seq`. Never row position.**

Measured over all 13 surviving episodes, 23,425 ticks:

| | `seq` | `race_time` | `game_time` |
|---|---|---|---|
| width | 16 bit | 16 bit | **32 bit** |
| range | **~9 min of play** | 655 s | ~49.7 days |
| resets | on wrap | **every race; 0 outside a race** | client restart only |
| duplicates | 0 | 4 in one episode | **0** |
| monotonic | 12 of 13 episodes | within a race only | **13 of 13** |
| resolution | per game frame | 10 ms | **1 ms** |
| min observed gap | — | — | **8 ms** |

`seq` counts *game* frames, and the game renders at **~120 fps** — measured,
not assumed: median `seq` advance is 3.0 per captured frame at 45.7 Hz. So its
16 bits are about **9 minutes of play**, not the 18 an assumed 60 fps would
give and not the 24 the capture rate alone suggests. A single long session
crosses it, let alone a recorder left open across several runs. It is also
non-monotonic in `g5_river_opt2`.

*(Corrected 2026-09-08: this document first said ~18 minutes, from assuming
60 fps rather than measuring. The error made `seq` look twice as usable as it
is. The commit message of `9ec74ee` carries the original figure and is not
rewritten.)*

`race_time` returns literal `0` for every frame outside a race
(`strip.lua:ReadRaceTime`) and resets on every race start.

`game_time` collides only if two captures land in the same millisecond, i.e.
capture above 1000 Hz. The portal ceiling is ~45.7 Hz — roughly 20x headroom.

**Only its monotonicity is relied upon.** Nothing converts `game_time` to wall
clock. Its reset on client restart is therefore not a limitation: an episode
never spans one. Cross-episode ordering, if ever needed, comes from the
manifest's wall clock, not from here.

`seq` stays in the tick record as a **diagnostic**: gaps measure how many game
frames were missed between captures (capture health), and `seq == -1` still
marks a failed telemetry decode. It is not a key.

## 2. Frames bind to ticks through an explicit index

A stored frame carries **no identity of its own** — `session.py` writes
`cropped = image[F.BLOCK_PX:]`, removing the 8 telemetry rows before the frame
reaches disk. The pixels are anonymous.

So the format carries the binding explicitly:

    frames.bin        the frames actually stored
    frames_index      row -> game_time, one entry per stored frame
    ticks.jsonl       every tick, each carrying its own game_time
    manifest.json     run metadata, plus declared sparseness

**No consumer may infer that row N is tick N.** With an explicit index,
sparseness is declared rather than inferred, and a broken binding fails as a
missing key instead of returning the wrong frame.

## 3. Takeover episodes are sparse by design

A policy flight stores:

- **frames only for takeover spans** — the operator-controlled stretches, which
  are the only part that becomes training data (`extract_chunks` defaults to
  `require_source="human"` and rejects any chunk straddling a policy/human
  boundary);
- **the full tick stream** — every tick, including policy-driven ones, carrying
  predictions, decisions, actions and telemetry. Cheap: it is text.

This is the storage shape the owner asked for: "only live takeover frames, all
other metadata about predictions, decisions, actions, telemetry saved in a
non-data-taxing manner."

The manifest **declares** the sparseness and the spans. It is not inferable
from file lengths, and nothing may try.

## 4. Frames are recorded raw

**1920 x 1072 x 3 uint8, no encoding, this round.**

25 sections at the measured mean of 2,407 frames is **346 GiB against 1.1 TB
free**. It fits. The disk pressure that made compression urgent is gone — it
was 166 GB free when the question was first asked.

Deferred rather than rejected. Revisit past **30-50 sections**:

| sections | raw | at 960 px |
|---:|---:|---:|
| 25 | 346 GiB | 87 GiB |
| 30 | 414 GiB | 104 GiB |
| 50 | **690 GiB** | 173 GiB |

Why not now: lossy encoding shifts pixels, and the detector is threshold-based.
A confidence crossing the threshold does not degrade a detection, it **deletes**
it — which sets `cur.fresh` to 0, which swings the image gate from x0.10 to
x1.00 for that tick. A one-frame pixel wobble becomes a 10x discontinuity in
what the policy sees. Validating that needs a detector you intend to keep and
data representative of what you fly; you will have both after this round and
have neither now.

**The 960 px option**, parked for the same review: `train_yolo.py --imgsz`
defaults to 960, DINO uses 252x448, the policy 144x256 — so **960 is the
largest resolution any machine consumer reads**. Anything above it serves human
labelling and future higher-resolution detectors only. Storing the archive at
960 is 4x smaller with no codec artifacts and no validation burden. It is
parked solely because whether 960 is enough to label a distant ring is a
judgement about the operator's eyes, not a measurable quantity. Worth testing
opportunistically during the round.

## 5. Raw frames are a staging tier

> **Overruled by the owner, 2026-09-10: raw frames are retained, not deleted.**
> Deletion is not an option in the foreseeable future. Compression is being
> considered instead, but only after labelling at 960 px has been tested — the
> open question is whether a distant ring is still labellable at that
> resolution (§4). The tier table below is kept as the original reasoning; its
> "deletable once its derivatives exist" column no longer applies.

The rule missing last time, and the reason 1.27 TB accumulated.

| tier | what | lifetime |
|---|---|---|
| raw episode | `frames.bin` at capture resolution | **staging** — deletable once its derivatives exist |
| frame cache | 144x256, the policy's actual input | durable |
| detections | cached detector output | durable |
| labels + vision store | extracted labelled frames | durable |

The derivative tiers are ~56x smaller than raw (110 KB vs 6.17 MB per frame)
and are what training actually reads — `frame_cache` exists because streaming
raw frames left training I/O-bound at 4% GPU utilisation.

An episode's raw frames are safe to delete once: labels are extracted **and
verified against the source**, detections are cached, and the frame cache is
built. `scripts/extract_vision_store.py` + `scripts/verify_vision_store.py` are
the pattern — the verification ran three times, byte-for-byte, while both
copies still existed, and it can never be run again afterwards.

## 6. No altitude

`UnitPosition` returns `posY, posX, posZ, instanceID`; the addon reads only the
first two (`strip.lua:161`), because `posZ` is always 0 in the open world. There
is no `z` in the field table or the schema.

Ring maps are therefore **2D**. That is sufficient for completion %,
progress-at-takeover, per-ring difficulty and cross-course normalisation. It is
not sufficient for 3D range-to-ring or vertical approach angle.

Estimating altitude was considered and **rejected** by the owner: no ground
truth exists to validate an estimate against.

---

## What was checked and found NOT to be a problem

Recorded so the same measurements are not redone:

- **Telemetry rate.** No bottleneck. The addon repaints on `OnUpdate` with no
  throttle, faster than capture — `seq` changes on 3,056 of 3,057 ticks. The
  only ceiling is capture at ~45.7 Hz, which is the XDG portal path. Raising it
  costs proportional disk per second.
- **Position freshness.** `x` and `y` change on 97% / 92% of frames. Position is
  fresh, not stale. An earlier claim that it lagged at ~20 Hz was wrong — it
  generalised from a comment about `facing`.
- **`ground_speed` reading 0.** Correct behaviour, not a dead field: the
  measured recording is 98.7% gliding, and ground speed is zero while gliding.
- **`facing` changing at ~16 Hz.** Not a rate limit. 41% of its changes are on
  consecutive frames; the long gaps are straight flight. A rate cap would show a
  hard floor at 2-3 frames and does not.

The last three were mistakes of method: measuring how often a value *changes*
and reading that as how often it *updates*. That only holds for a quantity that
is always changing. Position qualifies; heading and ground speed do not.

## Still open, deliberately

- **Holdout.** `atlas.holdout` is empty. The intended unit is held-out
  **courses**, which `stages.json`'s field cannot express. Decided during the
  recording round, before any result is looked at.
- **Encoding**, per section 4.
- **`seq` width.** 16 bits is now merely a diagnostic constraint rather than a
  correctness one. Widening it is cheap while re-recording, and buys nothing
  that `game_time` does not already provide.
