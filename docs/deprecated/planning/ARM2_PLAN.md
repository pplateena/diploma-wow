# Arm 2 — "new cleans + old cleans + takeover": what it costs and what it is

Investigation, 2026-08-27. Nothing was trained; nothing under `data/` was
written. Every working artifact below was built under `/tmp/`. Each number is
followed by the command that produced it.

---

## Recommendation, first

**Arm 2 is runnable tonight, and the expensive thing the brief expected is not
there.** No re-observation is needed: the detections for all 78 old episodes
already exist under `data/detections/hybrid/`, are provably complete, and are
**byte-for-byte identical** to what the gen5 emitter produces from the same
observations. The only thing missing is the `emitted.json` done-marker, which
`episode_matrix` hard-requires. Re-deriving all 78 into one arm-2 detection
root, markers included, took a measured **26.3 s** on 7 CPU jobs and no GPU.

Do this:

1. **Build the merged detection root** (26 s, script in §6).
2. **Train one arm-2 model** with the equal-thirds mix — `33,069` train
   chunks, mix reported ACHIEVED — holding gate, spec, seed, horizon and
   holdout identical to `g5_pass`, so the *only* difference from arm 1 is the
   data. Estimated 3–4 min.
3. **Fly it against `g5_pass`.** The offline metric could not rank arm 1's
   three gates (devlog 2026-08-27) and there is no reason to think it will
   rank a data change either; the holdout number is a sanity check, not the
   verdict.

**The thing to decide before running it, which is a judgement call and not a
mechanical one:** the `eval` section is `14,624` chunks — 32.4% of the whole
arm-2 universe and 85% of everything called "takeover". Those are human
takeover ticks recorded while *superseded* policies were flying. The genuine
DAgger corpus (`dagger` + `takeover`) is `2,669` chunks, 5.9%. "Old cleans +
takeover" therefore means two very different datasets depending on whether
`eval` counts, and §5 has the confound that comes with it. If you want the
smaller, cleaner claim, drop `eval` — §7 gives that variant.

**If time runs very short**, cut in this order: the natural-composition
control run; then `eval`; never the merged detection root (it is 26 s) and
never the holdout (it is already correct and unchanged).

---

## 1. The blockers, concretely

| # | Blocker | Real? | Cost to clear |
|---|---|---|---|
| 1 | Old episodes have no detections under `data/detections_gen5/` | **Yes** | 26.3 s (see below) |
| 2 | Old detections in `data/detections/hybrid/` have **no `emitted.json`** | **Yes — this is the actual blocker** | same 26.3 s |
| 3 | `emit_gen5.py` cannot re-emit from the old observation store | **Yes**, and it should not be forced | route around it (§6) |
| 4 | Frame cache missing for arm-2 episodes | **No** — 87/87 cached | 0 |
| 5 | Compaction breaks chunk extraction (`max_gap_s`) | **No** — 4 chunks lost in total | 0 |
| 6 | Compaction breaks the seq join to old detections | **No** — 99.99% coverage | 0 |
| 7 | Arm-2 candidates missing from `course_plan_gen5.json` | **No** — all 87 present with valid sections | 0 |
| 8 | `--holdout-fraction 0.2` stops working | **No** — identical 1,430 chunks | 0 |

### Blocker 1 & 2, verbatim

```
.venv/bin/python -c "<episode_matrix('run21', ...) against each root>"

data/detections_gen5: FileNotFoundError: no detections for run21 in
  data/detections_gen5/density_lb050_p098_pk050_cur020_nex040 — run the gen5
  observe/emit pass for this episode (no cross-variant fallback)

data/detections/hybrid: FileNotFoundError: run21:
  data/detections/hybrid/.../run21/detections.jsonl exists but emitted.json
  does not — the emit pass did not finish for this episode
```

So the detections are *there*; the marker that says the emit pass finished is
not, because the old `scripts/perception/emit.py` never wrote one. That guard
is correct and should not be defeated by hand — but it can be satisfied by
re-running a real emit pass, which costs seconds (§6).

### Blocker 3 — why `emit_gen5.py --obs-root data/observations/hybrid` does not work

Two independent reasons, both by design:

* the old observation directories have **no `index.json`** sidecar, so
  `obs_state()` returns `partial` for all 78;
* `obs_state()` compares the observation store's recorded `source` fingerprint
  against the episode's current one. Old stores record **no `source` at all**,
  and for 54 of the 78 the episode has since been compacted, so the
  observations legitimately no longer describe the episode on disk.

```
.venv/bin/python -u scripts/gen5/emit_gen5.py --status --detail \
    --obs-root data/observations/hybrid --out-root data/detections/hybrid
# -> every one of the 78: obs=partial emit=partial
```

Writing a `source` fingerprint into those stores to get past it would be a
**false statement** for 54 episodes:

```
observations still match the episode on disk: 24/78   (clean 11, eval 13)
compacted after observing:                    54      (dagger 6, eval 47, takeover 1)
   frames observed 94,757  vs  frames now 47,692
```

Do not do that. §6 goes around the state machine instead, using the same
library functions and writing only into a new tree.

### Blockers 4–8, measured

**Frame cache — no gap at all.**

```
.venv/bin/python -u scripts/gen5/train_policy_gen5.py \
  --sections clean clean-optimal clean-bad dagger takeover eval \
  --holdout-fraction 0.2 --detections density_lb050_p098_pk050_cur020_nex040 --dry-run
# frame cache 144x256: 87/87 episodes
```
`data/frame_cache/144x256` holds 214 entries, 18 GiB. Every arm-2 candidate is
covered. The "~5× slower epoch" risk does not apply.

**Compaction vs `max_gap_s` — 4 chunks, total.** Chunks extracted at
`max_gap_s=0.5` (default) against `max_gap_s=1e9`:

| section | eps | ticks | chunks @0.5s | chunks @∞ | lost to the gap guard |
|---|---:|---:|---:|---:|---:|
| clean | 11 | 33,960 | 16,833 | 16,833 | 0 |
| clean-bad | 3 | 11,138 | 5,396 | 5,396 | 0 |
| clean-optimal | 6 | 14,445 | 7,153 | 7,153 | 0 |
| dagger | 6 | 7,444 | 2,176 | 2,176 | 0 |
| eval | 60 | 48,057 | 14,624 | 14,628 | **4** |
| takeover | 1 | 1,536 | 493 | 493 | 0 |
| **TOTAL** | **87** | **116,580** | **46,675** | **46,679** | **4** |

Takeover-mode compaction kept the human stretches contiguous, so the guard
costs essentially nothing. *(`/tmp/arm2_probe.py`, `collect_samples` at
horizon 8 / stride 2 / target_shift 1.)*

**Compaction vs the seq join — 99.99%.** The old detections cover the
*pre*-compaction frames; the surviving ticks still find their rows:

| section | eps | ticks | matched by seq | coverage |
|---|---:|---:|---:|---:|
| clean | 11 | 33,960 | 33,960 | 100.00% |
| dagger | 6 | 7,444 | 7,444 | 100.00% |
| eval | 60 | 48,057 | 48,046 | 99.98% |
| takeover | 1 | 1,536 | 1,536 | 100.00% |
| **TOTAL** | **78** | **90,997** | **90,986** | **99.99%** |

The 11 misses are the sentinel-`seq` ticks in
`evalrr40_facing_vec256_wild_preserve` — excluded by design, not by accident.
Zero duplicate-seq errors across all 78. *(`/tmp/cov.py`, using
`read_detection_rows` + `align_detections` from `training_gen5`.)*

**The plan — complete.** All 87 arm-2 candidates have a row in
`data/course_plan_gen5.json` with a valid section: `eval` 60, `clean` 11,
`dagger` 6, `clean-optimal` 6, `clean-bad` 3, `takeover` 1. Nothing is refused
as `unknown`. Cosmetic wart, unchanged from the devlog's standing items: the
nine gen5 rows still carry `n_frames: 0`, and the plan's `n_frames` for the
compacted flights is the pre-compaction count.

---

## 2. What is actually available, in chunks

One command, the whole universe, no mix:

```
.venv/bin/python -u scripts/gen5/train_policy_gen5.py \
  --sections clean clean-optimal clean-bad dagger takeover eval \
  --holdout-fraction 0.2 \
  --detections density_lb050_p098_pk050_cur020_nex040 --dry-run
```

| section | episodes | train chunks | share |
|---|---:|---:|---:|
| clean (run21–run31) | 11 | 16,833 | 37.3% |
| eval | 60 | 14,624 | 32.4% |
| clean-optimal (gen5) | 6 | 5,627 | 12.5% |
| clean-bad (gen5) | 3 | 5,396 | 12.0% |
| dagger | 6 | 2,176 | 4.8% |
| takeover | 1 | 493 | 1.1% |
| **TOTAL** | **87** | **45,149** | **100%** |

Holdout: 1,430 chunks, 6 `clean-optimal` segments, 96 chunks purged — **byte
for byte the arm-1 holdout**. Runs in 4.4 s.

Grouped the way the owner thinks about it:

| group | sections | chunks |
|---|---|---:|
| new cleans | clean-optimal + clean-bad | **11,023** |
| old cleans | clean | **16,833** |
| takeover family | eval + dagger + takeover | **17,293** |

`11,023` is exactly arm 1's training count (`g5_pass.pt` meta:
`n_train_chunks: 11023`, `n_holdout_chunks: 1430`, `purge_ticks: 9`,
`segment_achieved: True`). **Arm 2 is arm 1 plus two disjoint additions** —
nothing about the gen5 contribution changes — which is what makes the two
directly comparable.

One episode contributes nothing: `eval_dag_mix_d10_1`, 310 ticks, 0 chunks.

### How much of "takeover" is really takeover

Fraction of ticks whose `action.source == "human"` (`require_source="human"`
is what makes an eval episode contribute only its takeover ticks):

| section | ticks | human ticks | human % |
|---|---:|---:|---:|
| clean | 33,960 | 33,960 | 100.0% |
| clean-optimal | 14,445 | 14,433 | 99.9% |
| clean-bad | 11,138 | 11,101 | 99.7% |
| dagger | 7,444 | 5,240 | 70.4% |
| eval | 48,057 | 34,989 | 72.8% |
| takeover | 1,536 | 1,146 | 74.6% |

The takeover-mode compaction already did the filtering: what survives in the
eval directories is mostly the human corrections, not the policy's own flying.
So "eval" *is* a takeover corpus mechanically. Whether corrections aimed at
*old* policies are the demonstrations you want to clone is the judgement call
flagged in the recommendation.

---

## 3. The mixes, and which are achievable

`--mix` distributes over **sections**, and a section not named in the mix is
**dropped entirely** (`apply_mix` prints `dropped (not named in the mix)`). The
takeover family is three sections, so a group-level ratio has to be written out
per section, weighted by availability inside the group. All three below are
achievable; the binding constraint under `subsample` is always the *new cleans*
group at 11,023, since it is the smallest.

| target (new / old / takeover) | total chunks | discarded | achievable? |
|---|---:|---:|---|
| natural, no mix | 45,149 | 0 | yes — but gen5 is only 24.4% of it |
| **33 / 33 / 33** | **33,069** | 12,080 | **yes, verified ACHIEVED** |
| 40 / 30 / 30 | 27,557 | 17,592 | yes (arithmetic; not run) |
| 50 / 25 / 25 | 22,046 | 23,103 | yes (arithmetic; not run) |

The thirds mix, run through the real trainer:

```
.venv/bin/python -u scripts/gen5/train_policy_gen5.py \
  --sections clean clean-optimal clean-bad dagger takeover eval \
  --holdout-fraction 0.2 \
  --mix clean-optimal:0.170159,clean-bad:0.163174,clean:0.333333,eval:0.281887,dagger:0.041944,takeover:0.009503 \
  --detections density_lb050_p098_pk050_cur020_nex040 --dry-run
```
```
mix ... (mode subsample) — ACHIEVED
  section           requested  available  delivered   actual
  clean-optimal        17.0%       5627       5627   17.0%
  clean-bad            16.3%       5396       5396   16.3%
  clean                33.3%      16833      11023   33.3%
  eval                 28.2%      14624       9322   28.2%
  dagger                4.2%       2176       1387    4.2%
  takeover              1.0%        493        314    0.9%
  TOTAL                            45149      33069  100.0%
  12080 of 45149 available chunks discarded to hold the ratio
total: 33069 train / 1430 holdout chunks
```

Every gen5 chunk survives; 5,810 old-clean and 6,270 takeover chunks are
discarded. `--mix-mode oversample` instead keeps everything and repeats the
under-represented groups up to 17,293 each (≈51,880 chunks, ~1.6× duplication
of the gen5 chunks, ~3× the epoch cost of thirds). **Prefer `subsample`**:
duplicated chunks already overlap 6 of 8 ticks with their neighbours, and
repeating them is a second multiplier on the same correlation.

The owner's earlier ratios (70/30 and 30/70 optimal/bad) are *within* the new
cleans and are orthogonal to this — they can still be expressed, but combining
them with a three-group split means writing all six weights by hand.

---

## 4. The holdout — unchanged, and that is the point

`--holdout-fraction 0.2` over `clean-optimal` only still delivers exactly
**1,430 chunks over 6 segments, 96 purged, 9-tick purge width**, whether or not
old cleans and the takeover family are in the training set. `clean` and the
takeover sections are not in `--holdout-segment-sections`, so they contribute
wholly to training and cannot leak into the score. Arm-1 and arm-2 holdout
numbers are therefore measured on identical chunks.

Optional variant, if you want the holdout to cover more than three courses:

```
... --holdout-segment-sections clean-optimal clean
# HOLDOUT SET — 17 episodes, 4797 chunks  (clean 3367, clean-optimal 1430)
# TRAINING SET — 87 episodes, 41606 chunks
```

**Do not use it for the arm-1/arm-2 comparison** — it changes what is being
measured. It is a separate question (does the policy generalise across
courses), worth its own run if there is time.

---

## 5. The confound you have to write down

Arm 2 adds a large amount of footage **on the three holdout courses**:

| | chunks on wild / river / vakthros | chunks on the other 12 courses |
|---|---:|---:|
| arm 1 (clean-optimal + clean-bad) | 12,549 | 0 |
| arm 2, added by `clean` | 1,068 (run22, wild) | 15,765 |
| arm 2, added by eval+dagger+takeover | 12,177 | 5,116 |

11,625 of the 14,624 eval chunks are on the holdout's own three courses. So an
arm-2 holdout improvement could be *course familiarity* rather than a better
data strategy, and the holdout cannot distinguish those. Two honest responses:

* say so, and let the **flight** settle it (which is the standing position on
  this metric anyway); or
* run the eval-free variant in §7 as the control — it adds 16,833 old-clean
  chunks that are almost all on *other* courses, which pushes the opposite way.

Second, smaller caveat: the holdout is 4.3% of arm-2's training set against
11.5% of arm-1's. Same chunks, same absolute resolution; just note it before
reading a 0.3% rmse gap as meaningful.

---

## 6. Building the merged detection root — 26.3 s, measured

Both stores are the **same sensor**, verified from their own `meta.json`:
identical `select_params`, identical `yolo_2class.pt` md5
(`2628146a…`), identical head md5s (`e122e01…` / `084d9fd…`), identical
`observe_config` (`yolo_conf 0.1, iou 1.0, max_det 1000`). And re-emitting the
old observations with the gen5 `SelectParams` reproduces the stored files
**byte for byte, 78 of 78**:

```
re-emitted == stored, byte for byte: 78/78   differing: []
```

Completeness of the stored sets, independent of any marker:

```
episodes checked: 78   missing: 0
obs frames total: 138062   det rows total: 138062
mismatched (obs meta.frames / obs lines / det lines):    (none)
```

So the safe move is not to fabricate the marker — it is to run a real emit pass
into a new tree, which produces a genuine one. Paste this and run it:

```bash
cat > /tmp/arm2_emit.py <<'PY'
#!/usr/bin/env python3
"""Emit the old-tree episodes into ONE arm-2 detection root, with real markers.

Reads data/observations/hybrid/<ep>/ (stage-2, already on disk), applies the
gen5 SelectParams, writes <out>/<variant>/<ep>/{detections.jsonl,index.json,
emitted.json}. Neither existing store is written to. index.json is built from
the observation rows' own `seq`, so nothing is reconstructed from a source
that could disagree with the store.
"""
import json, sys, time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

from mountnav.perception_v2.record import read_observations, write_detections
from mountnav.perception_v2.select import SelectParams, select
from mountnav.perception_v2.emit import emit

VARIANT = "density_lb050_p098_pk050_cur020_nex040"
PARAMS = SelectParams(mass="density", label_bonus=0.05, patch_min_score=0.98,
                      peak_frac=0.5, yolo_min_conf=0.0,
                      min_mass=(("current", 0.20), ("next", 0.40)))
CLASSES = ("current", "next")
OBS = Path("data/observations/hybrid")
SECTIONS = ("clean", "dagger", "eval", "takeover")


def one(args):
    name, out_root = args
    obs_dir = OBS / name
    out = Path(out_root) / VARIANT / name
    observations = read_observations(obs_dir)
    dets = [emit(o, select(o, PARAMS)) for o in observations]
    out.mkdir(parents=True, exist_ok=True)
    write_detections(out, dets)
    seqs = [int(o.seq) for o in observations]
    idx = {"n_rows": len(seqs), "frame_idx": list(range(len(seqs))), "seq": seqs,
           "sentinel_frames": [i for i, s in enumerate(seqs) if s < 0],
           "n_sentinel": sum(1 for s in seqs if s < 0)}
    (out / "index.json").write_text(json.dumps(idx))
    present = {c: sum(1 for d in dets if (d.of(c) and d.of(c).present)) for c in CLASSES}
    (out / "emitted.json").write_text(json.dumps({
        "episode": name, "n_rows": len(dets), "n_sentinel_seq": idx["n_sentinel"],
        "present": present,
        "source": json.loads((obs_dir / "meta.json").read_text()).get("source"),
        "written_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }, indent=2))
    return name, len(dets)


def main(out_root, jobs=7):
    plan = json.loads(Path("data/course_plan_gen5.json").read_text())
    names = [r["run_hint"] for r in plan if r["section"] in SECTIONS]
    t0 = time.perf_counter(); n = 0
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for name, k in pool.map(one, [(x, out_root) for x in names]):
            n += k
    dt = time.perf_counter() - t0
    print(f"{len(names)} episodes, {n} frames in {dt:.1f}s "
          f"({dt/n*1000:.2f} ms/frame, {jobs} jobs)")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 7)
PY

V=density_lb050_p098_pk050_cur020_nex040
ROOT=data/detections_arm2

.venv/bin/python -u /tmp/arm2_emit.py $ROOT 7
# measured: 78 episodes, 138062 frames in 26.3s (0.19 ms/frame, 7 jobs)

# the gen5 nine, linked in unchanged
for e in g5_wild_opt1 g5_wild_opt2 g5_wild_bad1 \
         g5_river_opt1 g5_river_opt2 g5_river_bad1 \
         g5_vak_opt1 g5_vak_opt2 g5_vak_bad1; do
  ln -sfn "$PWD/data/detections_gen5/$V/$e" "$ROOT/$V/$e"
done

# the gen5 meta.json — it is the one that carries lineage.weights_stage,
# so the checkpoint records stage=hybrid from evidence, not from a fallback
cp data/detections_gen5/$V/meta.json $ROOT/$V/meta.json

ls $ROOT/$V | grep -v meta.json | wc -l      # -> 87
du -sh $ROOT                                  # -> 41M
```

Verified end to end against this tree (`/tmp/arm2_det`, same recipe):

```
provenance: hybrid | .../meta.json: lineage.weights_stage
collect_samples:                    1.7s
build_episode_matrices (87 eps):    2.7s
assemble_features (45149, 18):      0.1s
matrices: 86    episodes below 99% seq coverage: 1
   evalrr40_facing_vec256_wild_preserve   93.04%  ticks=158 sentinel=11
```
(`/tmp/feat_probe.py`, `g5_pass`'s exact 18-column spec. 86 matrices, not 87 —
`eval_dag_mix_d10_1` contributes no chunks and is never read.)

Note the `meta.json` copy matters: the *old* observation stores record `stage`
but not `weights_stage`, so a `meta.json` written from them would leave
`lineage.weights_stage: null`, and `train_policy_gen5.py` would print a warning
and fall back to `data/stages.json`. The answer would still be `hybrid`, but it
would be recorded as a guess. Copying the gen5 meta avoids that entirely, and
is honest because both stores' lineage is md5-identical.

The one bookkeeping wart left: that `meta.json`'s `episodes` list names only
the nine. Nothing reads it — `detections_provenance` reads `stage`,
`select_params` and `lineage.observe_config` — but fix it with `jq` if you want
the tree self-describing.

---

## 7. The commands

**Arm 2, thirds** — the recommended run. Everything but `--sections`, `--mix`,
`--det-root` and `--out` is identical to `g5_pass`.

```bash
V=density_lb050_p098_pk050_cur020_nex040
.venv/bin/python -u scripts/gen5/train_policy_gen5.py \
  --sections clean clean-optimal clean-bad dagger takeover eval \
  --holdout-fraction 0.2 \
  --mix clean-optimal:0.170159,clean-bad:0.163174,clean:0.333333,eval:0.281887,dagger:0.041944,takeover:0.009503 \
  --spec WITH_PASSAGE \
  --add-columns @cur.recency:0.30 @nxt.recency:0.30 @glide_decel @boost \
  --gate sliding --tau 0.30 --gate-alpha 0.10 \
  --horizon 8 --stride 2 --target-shift 1 --epochs 8 --batch-size 64 --seed 0 \
  --detections $V --det-root data/detections_arm2 \
  --out data/models/hybrid/policies/arm2_thirds.pt
```
33,069 train / 1,430 holdout.

The spec/gate flags above are **not** the trainer's defaults — they are
`g5_pass`'s, reconstructed from its checkpoint meta and verified to reproduce
its exact 18-column vector and both gate columns (`@cur.recency:0.30`,
`@nxt.recency:0.30`). The trainer defaults to `--gate any` and a bare
14-column `WITH_PASSAGE`, which would make arm 2 differ from arm 1 in three
ways at once. Copy the block verbatim.

**Arm 2 without eval** — the smaller, cleaner claim, and the control for §5.
New 11,023 / old 16,833 / dagger+takeover 2,669; equal thirds is not achievable
here (the takeover group is too small to carry a third without discarding most
of the rest), so this is 45/45/10:

```bash
.venv/bin/python -u scripts/gen5/train_policy_gen5.py \
  --sections clean clean-optimal clean-bad dagger takeover \
  --holdout-fraction 0.2 \
  --mix clean-optimal:0.229715,clean-bad:0.220285,clean:0.450000,dagger:0.081529,takeover:0.018471 \
  --spec WITH_PASSAGE \
  --add-columns @cur.recency:0.30 @nxt.recency:0.30 @glide_decel @boost \
  --gate sliding --tau 0.30 --gate-alpha 0.10 \
  --horizon 8 --stride 2 --target-shift 1 --epochs 8 --batch-size 64 --seed 0 \
  --detections $V --det-root data/detections_arm2 \
  --out data/models/hybrid/policies/arm2_noeval.pt
```
Verified ACHIEVED by the trainer: **24,495 train / 1,430 holdout**, delivered
5,627 / 5,396 / 11,023 / 1,997 / 452, with 6,030 of 30,525 available chunks
discarded to hold the ratio. Note that dagger and takeover are nearly fully
used here (92%), which is the point — the real DAgger corpus is small.

**Arm 2, natural composition** — the "more is more" control, 45,149 chunks, no
`--mix` at all. Cut this one first if time is short.

---

## 8. Wall time

| stage | cost | basis |
|---|---|---|
| build merged detection root | **26.3 s** | measured, 7 jobs, 138,062 frames |
| selection + chunk extraction | **1.7 s** | measured, 87 episodes |
| detection matrices + features | **2.8 s** | measured, 87 episodes |
| training, 8 epochs @ 24,495 chunks (no-eval) | **≈ 2–2.5 min** | *estimated*, see below |
| training, 8 epochs @ 33,069 chunks (thirds) | **≈ 2.5–3.5 min** | *estimated* |
| training, 8 epochs @ 45,149 chunks (natural) | **≈ 3.5–5 min** | *estimated* |
| **arm-2 thirds, end to end** | **≈ 4 min** | |

The training figure is **not measured** — measuring it means training, which
was out of scope here. Its basis: the DataLoader alone delivers 0.385 ms/chunk
(12,800 chunks in 4.93 s, 4 workers, 144×256 cached frames, RTX 3070), i.e. a
12.7 s/epoch I/O floor at 33,069 chunks; and arm 1's three checkpoints are
stamped 03:35:55 / 03:37:06 / 03:37:50, so a full 8-epoch run at 11,023 chunks
took 44–71 s wall, against a 4.2 s/epoch I/O floor at that size. Scaling the
model's share linearly gives ~16–25 s/epoch at 33,069.

No GPU time is needed before training. Re-observation, had it been necessary,
would have cost 90,997 frames × 14–16 ms ≈ **21–24 min** of GPU — that is the
number this plan avoids.

---

## 9. What could not be measured

* **Epoch wall time for arm 2** — would require training. Estimated above with
  its basis stated.
* **Whether the eval-family corrections help or hurt.** This is the actual
  research question and no offline number available here answers it; the
  devlog's own conclusion is that `amp_yaw` ranked arm 1 backwards against the
  flight.
* **The 40/30/30 and 50/25/25 rows of §3** are arithmetic from the measured
  availabilities, not trainer-reported ACHIEVED lines. The thirds and the
  45/45/10 mixes were both put through the tool.
* **`review.txt` for the nine gen5 runs still does not exist** (devlog standing
  item). Arm 2 inherits that gap: the primary evidence for the data it is built
  on is still only numeric.
