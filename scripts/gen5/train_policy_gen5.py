#!/usr/bin/env python3
"""Train a gen5 hybrid policy — with a composition guard that cannot be bypassed.

WHY THIS SCRIPT EXISTS
----------------------
An audit on 2026-08-27 found that **40.5% of the g3/g4 policy training set
was data the project's own rules exclude**, and that the holdout every
offline number was scored against contained `run5` — 30.4 ability presses
per race, the worst flying in the dataset, tagged section `optimal`.

The cause was not a wrong filter. `--sections clean` filtered
`discover_episodes` and governed only the 11 of 98 rows that door found;
`--add-episodes` (83 rows) and `--holdout` (4 rows) appended episodes with
no section check at all. The filter printed reassuringly the whole time.

Here there is **one** function that produces episodes,
`mountnav.policy.training_gen5.select_episodes`, and its section check runs
over the FINAL UNION of every door as the last step — so `discover`,
`--add-episodes` and `--holdout` are all checked by construction, and so is
any door added later. The full composition of both the training and the
holdout set is printed before a single batch is loaded, and anything outside
`--allowed-sections` refuses to train.

USAGE
-----
    # what would be trained on, no training (the audit view)
    .venv/bin/python -u scripts/gen5/train_policy_gen5.py \\
        --holdout run25 run29 --detections <variant> --dry-run

    # a two-way mix over CHUNKS
    .venv/bin/python -u scripts/gen5/train_policy_gen5.py \\
        --sections clean-optimal clean-bad \\
        --mix clean-optimal:0.7,clean-bad:0.3 \\
        --detections <variant> --holdout run25 run29 \\
        --out data/models/gen5/policies/g5_co70_cb30.pt

    # three-way, adding the takeover family through --add-episodes
    #   (which is section-checked here exactly like discovery is)
    .venv/bin/python -u scripts/gen5/train_policy_gen5.py \\
        --sections clean-optimal clean-bad \\
        --add-episodes dag_archive_ambit dag_vakthros \\
        --mix clean-optimal:0.3,clean-bad:0.3,takeover:0.3 \\
        --detections <variant> --holdout run25 run29 \\
        --out data/models/gen5/policies/g5_three_way.pt

MIX SYNTAX
----------
`--mix SECTION:FRACTION[,SECTION:FRACTION...]`. Fractions are shares of the
**training chunk count**, not of episodes — gen5 episodes run 500-1800
chunks each, so an episode-level ratio would not mean what it says. Weights
need not sum to 1 (`a:0.3,b:0.3,c:0.3` normalises to thirds) and the
normalisation is printed. `--mix-mode subsample` (default) holds the ratio
by discarding from over-represented sections; `--mix-mode oversample` holds
it by repeating chunks from under-represented ones instead.

A requested mix is **always** reported as ACHIEVED or NOT ACHIEVED next to
what was actually delivered per section. A section named in the mix with
zero available chunks refuses to train unless `--allow-partial-mix` is
given, which renormalises over what exists and says so. The mix applies to
training only — mixing a holdout would change what is being measured.

HOLDOUT: WHOLE EPISODES, CONTIGUOUS SEGMENTS, OR BOTH
-----------------------------------------------------
`--holdout` holds out whole episodes. At gen5's size that is expensive: 9
human runs across 3 courses, so one episode is ~11% of the data and two of
the three courses end up entirely unmeasured.

`--holdout-fraction 0.2` instead carves a **contiguous** 20% of each
eligible episode's chunks out as holdout, so every course is both trained on
and scored. This is blocked cross-validation, and it is contiguous for a
reason: chunks overlap. At `horizon=8, stride=2` a chunk spans 8 ticks and
the next starts 2 ticks later, so consecutive chunks share 6 of their 8
ticks. A randomly held-out chunk therefore has near-identical twins on the
training side, and the holdout would measure memorisation while reading as
an excellent score — the same way `run5` sitting in the g3/g4 holdout
produced numbers that meant nothing.

- **Purge.** Every training chunk sharing ANY tick with the holdout span is
  dropped, plus a margin of `--purge-ticks` (default `horizon +
  target_shift`, which is the width of one chunk's tick footprint read
  straight off `extract_chunks`). Both the footprint and the purge width are
  printed.
- **Eligibility** is `clean-optimal` only by default
  (`--holdout-segment-sections`). `clean-bad` runs are deliberate mistakes
  flown so the policy can learn the recovery; scoring against part of one
  asks "did the model reproduce my mistakes".
- **Which slice**: `--holdout-position middle` (default). Deterministic with
  no seed, so a rerun reproduces the split exactly, and it avoids the
  countdown and the finish — the least representative flying in an episode.
- The two mechanisms **coexist**, and the per-episode composition table has
  a `split` column showing whether a row's chunks came from a whole-episode
  holdout or a segment.

    .venv/bin/python -u scripts/gen5/train_policy_gen5.py \
        --sections clean-optimal clean-bad --holdout-fraction 0.2 \
        --detections <variant> \
        --out data/models/gen5/policies/g5_seg20.pt

WHAT IS UNVERIFIED
------------------
This has been exercised for correctness of selection, mixing, splitting,
reporting and end-to-end shape only. The train/holdout tick disjointness is
asserted directly in `tests/test_training_gen5.py`. Nothing here has been validated against a real
training run's *quality*: no gen5 checkpoint has been trained, no offline
number reproduced, no flight flown.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from mountnav.recorder.plan import generation_of  # noqa: E402
from mountnav.policy import features_v2
from mountnav.policy.dataset import DEFAULT_INPUT_HW, HybridChunkDataset
from mountnav.policy.eval import (
    baseline_repeat_prev, baseline_train_mean, baseline_zero, chunk_metrics,
    format_metrics_table,
)
from mountnav.policy.model import HybridPolicy, save_policy
from mountnav.policy.training_gen5 import (
    DEFAULT_ALLOWED_SECTIONS, DEFAULT_EPISODES_ROOT, DEFAULT_PLAN_PATH,
    DEFAULT_SEGMENT_SECTIONS, DETECTIONS_ROOT, ContaminatedSelection,
    MixUnachievable, apply_mix, assemble_features, build_episode_matrices,
    collect_samples, composition, default_purge_ticks, detections_dir,
    balance_turns, detections_provenance, fit_normalization, format_composition,
    frame_cache_report, format_state_filter, mixed_composition, normalize_all,
    parse_mix, restrict_to_exact_state, segment_holdout, select_episodes,
)
# gate resolution is imported, not recopied, so the two generations cannot
# drift: `gate_columns` resolves columns BY NAME and hard-errors when a gate
# column is absent or z-scored (the gate multiplies the feature tensor
# directly and needs [0, 1]).
from mountnav.policy.losses import chunk_jerk
from mountnav.policy.training_v2 import GATES, gate_columns
from mountnav.recorder.session import git_sha
from mountnav.stages import active_stage, default_stage, get_stage

SPECS = {name: getattr(features_v2, name)
         for name in ("MINIMAL", "WITH_PASSAGE", "LIKE_V1", "LIVE_BASELINE")}


def resolve_holdout(holdout, fraction, stage_of=None) -> list[str]:
    """The episodes to hold out, with the active stage as the default.

    `holdout is None` means the flag was not given at all; an explicit empty
    `--holdout` is respected as "hold nothing out by episode". The stage is
    consulted only when neither `--holdout` nor `--holdout-fraction` is given,
    so a fraction-only run is never silently widened.

    `stage_of` is injectable so tests never read the real data/stages.json.
    """
    if holdout is not None:
        return list(holdout)
    if fraction is not None:
        return []
    stage = (stage_of or (lambda: get_stage(active_stage())))()
    names = list(stage.holdout)
    print(f"holdout from data/stages.json (stage {stage.name!r}): "
          f"{names or '(none declared)'}")
    return names


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    # ---- data selection (every one of these goes through select_episodes)
    ap.add_argument("--episodes-root", type=Path, default=DEFAULT_EPISODES_ROOT)
    ap.add_argument("--course-plan", type=Path, default=DEFAULT_PLAN_PATH,
                    help="the gen5 plan. It is the only thing that says which "
                         "section an episode belongs to; a missing plan is an "
                         "error, not an empty default")
    ap.add_argument("--sections", nargs="+",
                    default=["clean", "clean-optimal", "clean-bad"],
                    help="sections the discovery door selects")
    ap.add_argument("--add-episodes", nargs="*", default=None,
                    help="extra episodes by name. SECTION-CHECKED like every "
                         "other door — this is the door that let 83 unfiltered "
                         "episodes into the g3/g4 training set")
    ap.add_argument("--holdout", nargs="*", default=None,
                    help="whole episodes to score on, never trained on. ALSO "
                         "section-checked — this is the door that put run5 in "
                         "the holdout every offline number was scored against. "
                         "Omitted (and no --holdout-fraction): the active stage's "
                         "declared holdout in data/stages.json. Pass it with no "
                         "names to hold nothing out by episode")
    ap.add_argument("--modes", nargs="+", default=None,
                    help="train only on these race modes (default, reverse, ...); "
                         "the holdout is not filtered, so mode-exclusive models "
                         "are scored on the same episodes. Recorded in the checkpoint")
    ap.add_argument("--holdout-fraction", type=float, default=None,
                    metavar="F",
                    help="carve a CONTIGUOUS F-share of each eligible "
                         "episode's chunks out as holdout, instead of (or as "
                         "well as) losing a whole episode. Blocked CV: random "
                         "chunks would leak, because at horizon=8/stride=2 "
                         "consecutive chunks share 6 of their 8 ticks, so a "
                         "randomly held-out chunk has near-identical twins in "
                         "training. Every training chunk sharing a tick with "
                         "the span is purged")
    ap.add_argument("--holdout-position", default="middle",
                    choices=("middle", "start", "end"),
                    help="which contiguous block. 'middle' (default) is "
                         "deterministic with no seed and avoids the countdown "
                         "and the finish, the least representative flying in "
                         "an episode")
    ap.add_argument("--holdout-segment-sections", nargs="+",
                    default=list(DEFAULT_SEGMENT_SECTIONS),
                    help=f"sections a segment may be carved out of; default "
                         f"{list(DEFAULT_SEGMENT_SECTIONS)}. `clean-bad` runs "
                         f"are deliberate mistakes flown so the policy can "
                         f"learn the recovery — scoring against part of one "
                         f"asks 'did the model reproduce my mistakes', which "
                         f"is not the question")
    ap.add_argument("--purge-ticks", type=int, default=None,
                    help="ticks purged either side of a holdout span. Default "
                         "is derived: horizon + target_shift, the width of one "
                         "chunk's tick footprint in extract_chunks")
    ap.add_argument("--allowed-sections", nargs="+",
                    default=list(DEFAULT_ALLOWED_SECTIONS),
                    help=f"the override. Sections policy training may use; "
                         f"default {list(DEFAULT_ALLOWED_SECTIONS)}. Naming "
                         f"anything beyond that prints a CONTAMINATION "
                         f"OVERRIDE banner and is recorded in the checkpoint "
                         f"meta")
    # ---- mixes
    ap.add_argument("--mix", default=None, metavar="SECTION:FRAC[,SECTION:FRAC...]",
                    help="per-section shares of the TRAINING CHUNK count (not "
                         "of episodes). e.g. clean-optimal:0.7,clean-bad:0.3 or "
                         "clean-optimal:0.3,clean-bad:0.3,takeover:0.3. Weights "
                         "need not sum to 1; normalisation is reported. Whether "
                         "the ratio was achievable, and what was actually "
                         "produced, is always printed")
    ap.add_argument("--mix-mode", default="subsample",
                    choices=("subsample", "oversample"),
                    help="subsample: hold the ratio by discarding from "
                         "over-represented sections (no repeats). oversample: "
                         "hold it by repeating chunks from under-represented "
                         "ones (keeps all data, duplicates samples)")
    ap.add_argument("--allow-partial-mix", action="store_true",
                    help="proceed when a section named in the mix has no "
                         "chunks, renormalising over what exists. Loud, and "
                         "recorded in the checkpoint meta")
    # ---- chunks
    ap.add_argument("--horizon", type=int, default=8)
    ap.add_argument("--stride", type=int, default=2)
    ap.add_argument("--target-shift", type=int, default=1)
    ap.add_argument("--max-gap-s", type=float, default=0.5,
                    help="reject a chunk whose internal tick spacing exceeds "
                         "this. Compacted episodes leave index-adjacent frames "
                         "seconds apart on the clock; many gen5 episodes are "
                         "compacted")
    ap.add_argument("--no-require-in-race", action="store_true")
    # ---- perception / features
    ap.add_argument("--detections", required=True,
                    help="detection variant directory name under --det-root, "
                         "as written by scripts/gen5/emit_gen5.py. No "
                         "cross-variant fallback: a missing, unfinished or "
                         "truncated set is an error")
    ap.add_argument("--det-root", type=Path, default=DETECTIONS_ROOT,
                    help="gen5 detection root (data/detections_gen5)")
    ap.add_argument("--spec", default="LIVE_BASELINE", choices=sorted(SPECS),
                    help="named column list (features_v2). Default LIVE_BASELINE: the exact 18 columns g3_pass_split / g5_bigdata / g5_gen3clean were trained on. Was WITH_PASSAGE (14) until 2026-09-10, older than every baseline")
    ap.add_argument("--columns", nargs="+", default=None)
    ap.add_argument("--add-columns", nargs="*", default=[])
    ap.add_argument("--history", type=int, default=1)
    ap.add_argument("--gate", default="sliding", choices=sorted(GATES),
                    help="how pixels are gated. Default sliding, as every surviving policy; needs the recency columns LIVE_BASELINE carries. Was \"any\" until 2026-09-10")
    ap.add_argument("--gate-alpha", type=float, default=0.1)
    ap.add_argument("--tau", type=float, default=0.30)
    # ---- model / optimisation
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--vec-embed", type=int, default=64)
    ap.add_argument("--img-embed", type=int, default=0)
    ap.add_argument("--freeze-backbone", action="store_true", default=True)
    ap.add_argument("--no-freeze-backbone", dest="freeze_backbone",
                    action="store_false")
    ap.add_argument("--epochs", type=int, default=8)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--loss", default="smooth_l1", choices=("mse", "l1", "smooth_l1"))
    ap.add_argument("--allow-holdout-course", action="store_true",
                    help="train on episodes from the HOLDOUT's course. Refused "
                         "by default: the holdout exists to be unseen terrain, "
                         "and since eval flights became selectable by name "
                         "(they carry no plan row) a wildStalom eval flight is "
                         "one typo away from the training set. Recorded in the "
                         "checkpoint when used")
    ap.add_argument("--balance-turn", nargs="*", default=None,
                    choices=("yaw", "pitch"), metavar="AXIS",
                    help="oversample the training chunks so each named axis "
                         "turns each way equally often (see "
                         "training_gen5.balance_turns). No argument means both "
                         "axes. Applied AFTER --mix, so the section shares it "
                         "delivered are disturbed - both outcomes are printed")
    ap.add_argument("--smooth-weight", type=float, default=0.0, metavar="W",
                    help="penalise the chunk's own jerk: W * mean((d2 pred)^2) "
                         "over the horizon, added to the loss. 0 disables it "
                         "(the default, and what every checkpoint before "
                         "2026-09-18 was trained with). Yaw reversals per second "
                         "rose from 0.65-0.75 at 0%% DAgger to 1.05-1.43 at 30%%, "
                         "and instability is the owner's main complaint about the "
                         "high-DAgger models; this targets it in the loss rather "
                         "than by changing the data")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--num-workers", type=int, default=4)
    ap.add_argument("--eval-every", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the composition of the training and holdout "
                         "sets, then stop. Nothing is loaded or trained")
    ap.add_argument("--out", type=Path, default=None,
                    help="checkpoint path; required unless --dry-run")
    return ap


def evaluate(policy, holdout_ds, holdout_samples, holdout_features,
             train_targets, device: str, batch_size: int) -> dict:
    targets = np.stack([s.target for s in holdout_samples])
    prev_actions = np.stack([s.prev_action for s in holdout_samples])
    horizon = targets.shape[1]
    policy.eval()
    loader = DataLoader(holdout_ds, batch_size=batch_size, shuffle=False,
                        num_workers=2)
    preds = []
    with torch.no_grad():
        for batch in loader:
            preds.append(policy(batch[0].to(device),
                                batch[1].to(device)).cpu().numpy())
    pred = np.concatenate(preds, axis=0)
    rows = {
        "policy": chunk_metrics(pred, targets),
        "zero": chunk_metrics(baseline_zero(targets), targets),
        "repeat_prev": chunk_metrics(
            baseline_repeat_prev(prev_actions, horizon), targets),
        "train_mean": chunk_metrics(
            baseline_train_mean(train_targets, len(targets)), targets),
    }
    print(format_metrics_table(rows))
    return rows


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.out is None and not args.dry_run:
        raise SystemExit("--out is required unless --dry-run")
    # The stage's holdout is the default, so the detector trainers (which have
    # always read it) and this one cannot disagree about which course is
    # unseen. Before 2026-09-10 this script ignored data/stages.json entirely
    # and the holdout had to be retyped on every command line.
    args.holdout = resolve_holdout(args.holdout, args.holdout_fraction)
    if not args.holdout and args.holdout_fraction is None:
        raise SystemExit("nothing is held out: pass --holdout (whole "
                         "episodes), --holdout-fraction (a contiguous segment "
                         "of each eligible episode), or both")
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    # ---- the vector
    cols = tuple(args.columns) if args.columns else SPECS[args.spec]
    cols = cols + tuple(c for c in args.add_columns if c not in cols)
    spec = features_v2.FeatureSpec(columns=cols, history=args.history)
    for complaint in spec.validate():
        print(f"  WARNING: {complaint}")
    gate_cols = gate_columns(spec, args.gate, args.tau)
    det_dir = detections_dir(args.detections, args.det_root)
    print(f"spec {args.spec if not args.columns else 'custom'}: "
          f"{spec.base_dim} columns x history {spec.history} = {spec.dim}")
    print(f"gate {args.gate!r} alpha={args.gate_alpha} -> "
          f"{[spec.columns[i] for i in gate_cols] or 'none (ungated)'}")
    print(f"detections: {det_dir}")
    if not det_dir.exists():
        if not args.dry_run:
            raise SystemExit(f"no detection set at {det_dir}")
        print("  (missing — --dry-run reports composition anyway)")
    # WHICH SENSOR, not just which name. The variant name is ambiguous across
    # detection trees (the same name exists under data/detections_gen5/,
    # data/detections/hybrid/ and data/detections/hybrid_lab2/), so the stage
    # is read out of the set's own meta.json and written into the checkpoint.
    # Without it `policy.live_v2.plan_v2` falls back to whatever stage the
    # live UI happens to be on, which on 2026-08-27 sent a gen5 policy looking
    # for its SelectParams under the archived mvp tree and blocked a flight.
    prov = detections_provenance(det_dir)
    det_stage = prov.stage
    stage_source = prov.stage_source
    if det_stage is None:
        det_stage = default_stage()
        stage_source = (f"{prov.stage_source} -> fell back to the active stage "
                        f"in data/stages.json")
        print(f"  WARNING: the detection set records no stage "
              f"({prov.stage_source}); recording {det_stage!r} from "
              f"data/stages.json instead. A flight against this checkpoint "
              f"will resolve weights and SelectParams out of that stage.")
    print(f"detections stage: {det_stage}  ({stage_source})")

    # ---- selection. ONE door, checked over the union.
    allowed = tuple(args.allowed_sections)
    override = sorted(set(allowed) - set(DEFAULT_ALLOWED_SECTIONS))
    print(f"\nallowed sections: {list(allowed)}")
    if override:
        print("=" * 72)
        print("  CONTAMINATION OVERRIDE — training on section(s) outside the "
              "default")
        print(f"  allowed set: {override}")
        print("  the default is "
              f"{list(DEFAULT_ALLOWED_SECTIONS)}; this is recorded in the "
              "checkpoint meta.")
        print("=" * 72)
    try:
        sel = select_episodes(
            episodes_root=args.episodes_root, plan_path=args.course_plan,
            sections=tuple(args.sections), add_episodes=args.add_episodes,
            holdout=tuple(args.holdout), allowed_sections=allowed,
            modes=args.modes)
    except ContaminatedSelection as exc:
        raise SystemExit(f"\nREFUSING TO TRAIN — contaminated selection\n{exc}")
    # Which plan file every section decision came from. The whole gen5 guard
    # rests on `section`, so "which plan said that" is not incidental — it is
    # the provenance of the refusal. Printed before the counts so it is the
    # first thing in the log, and recorded in the checkpoint meta as well.
    print(f"filled from plan: {args.course_plan}")
    print(f"selected {len(sel.train)} train / {len(sel.holdout)} holdout "
          f"episodes; {len(sel.skipped)} on disk not selected")
    if sel.course_overlap:
        if not args.allow_holdout_course:
            raise SystemExit(
                f"\nREFUSING TO TRAIN — {len(sel.course_overlap)} course(s) appear "
                f"in BOTH train and holdout: {list(sel.course_overlap)}.\n"
                f"  The holdout is unseen TERRAIN, not just unseen episodes.\n"
                f"  Training episodes on that course: "
                f"{[r.name for r in sel.train if r.course in set(sel.course_overlap)]}\n"
                f"  Pass --allow-holdout-course to do it anyway (recorded in the "
                f"checkpoint).")
        print("=" * 72)
        print(f"  HOLDOUT COURSE OVERRIDE — {list(sel.course_overlap)} is in both "
              f"train and holdout; this model is NOT an unseen-terrain result.")
        print("=" * 72)

    # ---- chunks + composition, printed BEFORE anything is loaded or trained
    require_in_race = not args.no_require_in_race
    train_chunks = collect_samples(sel.train, args.horizon, args.stride,
                                   require_in_race, args.target_shift,
                                   max_gap_s=args.max_gap_s)
    holdout_chunks = collect_samples(sel.holdout, args.horizon, args.stride,
                                     require_in_race, args.target_shift,
                                     max_gap_s=args.max_gap_s)
    # A selected episode that does not load is not a warning. Every episode
    # here was named by a section, a --add-episodes or a --holdout, so losing
    # one silently changes the experiment - and a pruned episode whose frame
    # binding disagrees with itself fails exactly here, by design.
    failed = [ec for ec in train_chunks + holdout_chunks if not ec.loaded]
    if failed:
        raise SystemExit("\nREFUSING TO TRAIN — selected episode(s) did not load:\n"
                         + "\n".join(f"  {ec.ref.name}: {ec.error}" for ec in failed))
    # Pruned DAgger episodes: keep only chunks whose detection-memory columns
    # match what a dense recording would have produced (exact_state_mask).
    state_stats = []
    if det_dir.exists():
        train_chunks, st_train = restrict_to_exact_state(train_chunks, spec, det_dir)
        holdout_chunks, st_hold = restrict_to_exact_state(holdout_chunks, spec, det_dir)
        state_stats = st_train + st_hold
        print()
        print(format_state_filter(state_stats))
    elif any(ec.observed is not None for ec in train_chunks + holdout_chunks):
        print("\n  (pruned episodes selected but no detection set yet - the "
              "exact-state filter has not run, so the counts below are an "
              "upper bound)")
    seg_outcome = None
    if args.holdout_fraction is not None:
        train_chunks, seg_holdout, seg_outcome = segment_holdout(
            train_chunks, args.holdout_fraction, args.horizon,
            args.target_shift, purge_ticks=args.purge_ticks,
            position=args.holdout_position,
            sections=tuple(args.holdout_segment_sections))
        holdout_chunks = holdout_chunks + seg_holdout
        print()
        print(seg_outcome.format())
        if not seg_outcome.achieved:
            print("  WARNING: the requested segment fraction was not "
                  "delivered on every eligible episode — see the notes above")
        if seg_outcome.n_holdout == 0:
            raise SystemExit(
                f"\n--holdout-fraction {args.holdout_fraction} produced no "
                f"holdout chunks: no selected episode is in "
                f"{list(args.holdout_segment_sections)}")

    print()
    print(format_composition("TRAINING SET", train_chunks))
    print()
    print(format_composition("HOLDOUT SET", holdout_chunks))

    # ---- mix
    train_samples = [s for ec in train_chunks for s in ec.samples]
    mix_outcome = None
    if args.mix:
        mix = parse_mix(args.mix)
        bad = sorted({n for n, _ in mix} - set(allowed))
        if bad:
            raise SystemExit(f"\nREFUSING TO TRAIN — --mix names section(s) "
                             f"{bad} outside --allowed-sections {list(allowed)}")
        try:
            train_samples, mix_outcome = apply_mix(
                train_chunks, mix, args.mix, mode=args.mix_mode,
                seed=args.seed, allow_partial=args.allow_partial_mix)
        except MixUnachievable as exc:
            raise SystemExit(f"\nREFUSING TO TRAIN — requested mix cannot be "
                             f"produced\n{exc}\n"
                             f"  pass --allow-partial-mix to train on the "
                             f"achievable subset instead (loudly)")
        print()
        print(mix_outcome.format())
        print()
        train_chunks = mixed_composition(train_chunks, train_samples)
        print(format_composition("TRAINING SET (after mix)", train_chunks))

    balance_outcome = None
    if args.balance_turn is not None:
        axes = tuple(args.balance_turn) or ("yaw", "pitch")
        train_samples, balance_outcome = balance_turns(train_samples, axes=axes,
                                                       seed=args.seed)
        print()
        print(balance_outcome.format())
        train_chunks = mixed_composition(train_chunks, train_samples)
        print()
        print(format_composition("TRAINING SET (after balance)", train_chunks,
                                 per_episode=False))

    holdout_samples = [s for ec in holdout_chunks for s in ec.samples]
    print(f"\ntotal: {len(train_samples)} train / {len(holdout_samples)} "
          f"holdout chunks")

    cached, uncached = frame_cache_report(sel.all, DEFAULT_INPUT_HW)
    print(f"frame cache {DEFAULT_INPUT_HW[0]}x{DEFAULT_INPUT_HW[1]}: "
          f"{len(cached)}/{len(cached) + len(uncached)} episodes")
    if uncached:
        print(f"  WARNING: no cache for {uncached[:8]}"
              f"{' ...' if len(uncached) > 8 else ''} — those read "
              f"full-resolution frames every epoch (~5x slower). Build it "
              f"with scripts/build_frame_cache.py")

    if args.dry_run:
        print("\n--dry-run: stopping before training.")
        return
    if not train_samples or not holdout_samples:
        raise SystemExit("no chunks extracted")

    # ---- features
    t0 = time.perf_counter()
    # one matrix per episode even when a segment holdout puts the same
    # episode on both sides of the split
    seen: set[str] = set()
    uniq = []
    for ec in train_chunks + holdout_chunks:
        if ec.samples and str(ec.ref.path) not in seen:
            seen.add(str(ec.ref.path))
            uniq.append(ec)
    raw_mats, mat_stats = build_episode_matrices(uniq, spec, det_dir)
    for st in [m for m in mat_stats if m.coverage < 0.5]:
        print(f"  WARNING: {st.episode}: only {st.coverage:.0%} of "
              f"{st.n_ticks} ticks matched a detection by seq "
              f"({st.n_sentinel} sentinel)")
    train_paths = {str(ec.ref.path) for ec in train_chunks if ec.samples}
    seg_spans = {} if seg_outcome is None else {
        str(ec.ref.path): sp.span
        for ec in holdout_chunks if ec.ref.split == "segment"
        for sp in seg_outcome.splits
        if sp.episode == ec.ref.name and sp.span}
    observed = {str(ec.ref.path): ec.observed for ec in train_chunks
                if ec.samples and ec.observed is not None}
    mean, std = fit_normalization(
        {k: v for k, v in raw_mats.items() if k in train_paths}, spec,
        exclude=seg_spans, observed=observed)
    mats = normalize_all(raw_mats, mean, std)
    train_features = assemble_features(train_samples, mats, spec)
    holdout_features = assemble_features(holdout_samples, mats, spec)
    print(f"features {train_features.shape} built in "
          f"{time.perf_counter() - t0:.1f}s")
    for i in gate_cols:
        col = train_features[:, i]
        if col.min() < -1e-6 or col.max() > 1 + 1e-6:
            raise SystemExit(f"gate column {spec.columns[i]!r} left [0,1] after "
                             f"normalization: min {col.min():.3f} "
                             f"max {col.max():.3f}")
    if gate_cols:
        opens = float(np.max(train_features[:, list(gate_cols)], axis=1).mean())
        print(f"gate: mean presence {opens:.3f} -> mean image multiplier "
              f"{1 - (1 - args.gate_alpha) * opens:.3f}")

    # ---- train
    train_targets = np.stack([s.target for s in train_samples])
    input_hw = tuple(DEFAULT_INPUT_HW)
    train_ds = HybridChunkDataset(train_samples, train_features, input_hw)
    holdout_ds = HybridChunkDataset(holdout_samples, holdout_features, input_hw)
    policy = HybridPolicy(input_dim=train_features.shape[1],
                          horizon=args.horizon, hidden=args.hidden,
                          input_hw=input_hw, vec_embed=args.vec_embed,
                          img_embed=args.img_embed, gate_col=-1,
                          gate_cols=gate_cols, gate_alpha=args.gate_alpha,
                          freeze_backbone=args.freeze_backbone).to(device)
    loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True,
                        num_workers=args.num_workers, drop_last=True,
                        pin_memory=(device == "cuda"),
                        persistent_workers=args.num_workers > 0)
    trainable = [p for p in policy.parameters() if p.requires_grad]
    optimizer = torch.optim.Adam(trainable, lr=args.lr,
                                 weight_decay=args.weight_decay)
    loss_fn = {"mse": torch.nn.MSELoss, "l1": torch.nn.L1Loss,
               "smooth_l1": torch.nn.SmoothL1Loss}[args.loss]()


    for epoch in range(args.epochs):
        policy.train()
        t0, total, n = time.perf_counter(), 0.0, 0
        for batch in loader:
            optimizer.zero_grad()
            out = policy(batch[0].to(device), batch[1].to(device))
            loss = loss_fn(out, batch[-1].to(device))
            if args.smooth_weight:
                loss = loss + args.smooth_weight * chunk_jerk(out)
            loss.backward()
            optimizer.step()
            total += loss.item()
            n += 1
        print(f"epoch {epoch + 1}/{args.epochs}  train_loss={total / max(n, 1):.4f}"
              f"  ({time.perf_counter() - t0:.1f}s)", flush=True)
        if args.eval_every and (epoch + 1) % args.eval_every == 0 \
                and epoch + 1 < args.epochs:
            evaluate(policy, holdout_ds, holdout_samples, holdout_features,
                     train_targets, device, args.batch_size)

    print("\nholdout evaluation (episodes never seen during training), degrees:")
    rows = evaluate(policy, holdout_ds, holdout_samples, holdout_features,
                    train_targets, device, args.batch_size)

    # ---- provenance: a checkpoint must be able to answer "what was I
    # trained on" without the shell history that produced it.
    def _eps(chunks):
        return [{"episode": ec.ref.name, "section": ec.ref.section,
                 "course": ec.ref.course, "door": ec.ref.door_label,
                 "split": ec.ref.split, "chunks": len(ec.samples)}
                for ec in chunks]

    trained_chunks = train_chunks      # already post-mix, if a mix was applied
    meta = {
        # `generation` is provenance only - the live loader routes on
        # `perception` / `feature_spec` (`live_v2.perception_generation`),
        # never on this. It was a literal "gen5", so an atlas policy trained on
        # g6 episodes would have said gen5 in its own checkpoint. It now names
        # the generation(s) of the episodes the chunks actually came from.
        "modes": list(sel.modes) or "all",
        "model": "hybrid", "perception": "v2",
        "generation": "+".join(sorted({generation_of(ec.ref.name)
                                       for ec in trained_chunks})) or "none",
        "detections": args.detections, "det_dir": str(det_dir),
        # ---- which sensor, and which tree it came out of. `stage` is what
        # the live loop resolves weights and SelectParams with; the rest say
        # where that answer came from and what the sensor actually was, so a
        # checkpoint can be audited without the detection tree still on disk.
        "stage": det_stage,
        "stage_source": stage_source,
        "det_root": str(args.det_root),
        "detections_select_params": prov.select_params,
        "detections_observe_config": prov.observe_config,
        "feature_spec": spec.to_dict(),
        "gate": args.gate, "gate_tau": args.tau,
        "gate_col_names": [spec.columns[i] for i in gate_cols],
        # ---- composition guard
        "allowed_sections": list(allowed),
        "allowed_sections_default": list(DEFAULT_ALLOWED_SECTIONS),
        "contamination_override": override,
        "requested_sections": list(args.sections),
        "course_plan": str(args.course_plan),
        "train_composition": {k: {"episodes": v[0], "chunks": v[1]}
                              for k, v in composition(trained_chunks).items()},
        "holdout_composition": {k: {"episodes": v[0], "chunks": v[1]}
                                for k, v in composition(holdout_chunks).items()},
        "train_episodes": _eps(trained_chunks),
        "holdout_episodes": _eps(holdout_chunks),
        "course_overlap_train_holdout": list(sel.course_overlap),
        # ---- segment holdout (blocked CV)
        "holdout_fraction": args.holdout_fraction,
        "holdout_position": args.holdout_position,
        "holdout_segment_sections": list(args.holdout_segment_sections),
        "purge_ticks": (None if seg_outcome is None else seg_outcome.purge_ticks),
        "chunk_footprint_ticks": default_purge_ticks(args.horizon,
                                                     args.target_shift),
        "segment_achieved": (None if seg_outcome is None
                             else seg_outcome.achieved),
        "segment_spans": (None if seg_outcome is None else [
            {"episode": sp.episode, "section": sp.section,
             "eligible": sp.eligible, "span": list(sp.span) if sp.span else None,
             "n_total": sp.n_total, "n_holdout": sp.n_holdout,
             "n_train": sp.n_train, "n_purged": sp.n_purged, "note": sp.note}
            for sp in seg_outcome.splits]),
        # ---- mix
        "mix": args.mix, "mix_mode": args.mix_mode,
        "mix_allow_partial": args.allow_partial_mix,
        "mix_achieved": None if mix_outcome is None else mix_outcome.achieved,
        "mix_delivered": None if mix_outcome is None else [
            {"section": r.section, "requested": r.requested,
             "available": r.available, "delivered": r.delivered}
            for r in mix_outcome.rows],
        "mix_notes": [] if mix_outcome is None else list(mix_outcome.notes),
        # ---- pruned episodes (2026-09-16)
        "normalization_ticks": "observed ticks only for pruned episodes",
        "exact_state_filter": [
            {"episode": s.episode, "before": s.before, "after": s.after,
             "observed_ticks": s.observed_ticks, "n_ticks": s.n_ticks}
            for s in state_stats],
        # ---- chunking / optimisation
        "n_train_chunks": len(train_samples),
        "n_holdout_chunks": len(holdout_samples),
        "horizon": args.horizon, "stride": args.stride,
        "target_shift": args.target_shift, "max_gap_s": args.max_gap_s,
        "require_in_race": require_in_race, "require_source": "human",
        "smooth_weight": args.smooth_weight,
        "allow_holdout_course": args.allow_holdout_course,
        "balance_turn": None if balance_outcome is None else {
            "axes": [r[0] for r in balance_outcome.axis_rows],
            "deadband_deg": balance_outcome.deadband,
            "before": balance_outcome.before, "after": balance_outcome.after,
            "rows": [{"axis": a, "neg": n, "pos": p, "straight": s, "after": af}
                     for a, n, p, s, af in balance_outcome.axis_rows]},
        "epochs": args.epochs, "lr": args.lr,
        "weight_decay": args.weight_decay, "batch_size": args.batch_size,
        "loss": args.loss, "seed": args.seed,
        "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"), "git_sha": git_sha(),
        "norm_mean": [float(v) for v in mean],
        "norm_std": [float(v) for v in std],
        "vec_embed": policy.vec_embed, "img_embed": policy.img_embed,
        "gate_col": policy.gate_col, "gate_cols": list(policy.gate_cols),
        "gate_alpha": policy.gate_alpha,
        "freeze_backbone": policy.freeze_backbone,
        "vec_drop": [], "vec_scale": [],
        "holdout_metrics": {k: dict(v) if isinstance(v, dict) else v
                            for k, v in (rows or {}).items()},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_policy(policy, args.out, meta=meta)
    print(f"saved -> {args.out}")
    print(json.dumps({k: meta[k] for k in
                      ("stage", "stage_source",
                       "allowed_sections", "contamination_override",
                       "train_composition", "holdout_composition",
                       "mix", "mix_achieved", "n_train_chunks")}, indent=2))


if __name__ == "__main__":
    sys.exit(main())
