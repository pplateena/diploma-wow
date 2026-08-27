#!/usr/bin/env python3
"""Train the chunked action policy (behavioral cloning) on recorded human runs.

MVP of the thesis's decision module (docs/devlog.md 2026-08-22): pixels-only
ResNet18 -> chunk of `--horizon` per-tick (dyaw, dpitch) degree deltas,
supervised by what the human actually did in the ticks after each frame —
extracted straight from `data/episodes/run*` recordings, no labels involved.

Held out by EPISODE (PROJECT.md's own methodology — frames within a run are
near-duplicates); the default holdout list matches the detectors'
run5/10/15/20 split, intersected with whatever episodes the section filter
selects. `run_control` is excluded from BOTH sides always — it stays a
completely untouched second-stage test.

**Sections (2026-08-22, user's correction):** the recordings are NOT all
demonstration-quality — `data/course_plan.json`'s `section` field says which
are: only the "optimal" runs (run1-5) are real, mostly-optimal race flying;
the "dirty" runs were recorded deliberately weird (varied
situations/positions for detector-label diversity), and a BC policy trained
on them faithfully reproduces that weirdness (confirmed live). Training
therefore defaults to `--sections optimal`; pass `--sections optimal dirty`
to reproduce the old rigged all-data training for comparison. Episodes on
disk but missing from the plan are treated as section "unknown" and only
selected if explicitly asked for.

Every evaluation prints the model next to the three persistence-class
baselines (zero / repeat-prev / train-mean); the model only means something
where it beats them. `--eval-only <ckpt>` skips training and scores an
existing checkpoint on the current selection's holdout — for honest
old-vs-new comparisons on identical samples.

Usage:
.venv/bin/python scripts/train_policy.py --out data/models/mvp/policy_resnet18_h8_optimal.pt
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader

from mountnav.stages import default_stage
from mountnav.policy.chunks import ChunkSample, extract_chunks
from mountnav.policy.dataset import DEFAULT_INPUT_HW, ChunkDataset, HybridChunkDataset
from mountnav.policy.eval import (
    baseline_repeat_prev, baseline_train_mean, baseline_zero, chunk_metrics,
    format_metrics_table,
)
from mountnav.policy.features import (
    FeatureConfig, column_names, resolve_columns, stream_columns)
from mountnav.policy.model import ChunkPolicy, HybridPolicy, load_policy, save_policy
from mountnav.viewer.labels_io import CURRENT
from mountnav.policy.training import (
    assemble_features, build_episode_matrices, default_cache_dir, fit_normalization,
    normalize_all, predict_vector, train_vector_policy,
)
from mountnav.recorder.session import git_sha
from mountnav.recorder.writer import read_episode

# Same names as scripts/train_dino_head.py's split; intersected with the
# section-filtered selection (e.g. optimal-only training holds out just run5).
DEFAULT_HOLDOUT = ["run5", "run10", "run15", "run20"]
EXCLUDED_EPISODES = {"run_control"}  # untouched second-stage test, never train/holdout


def load_sections(plan_path: Path) -> dict[str, str]:
    """run_hint -> section from data/course_plan.json; missing file -> {}."""
    if not plan_path.exists():
        return {}
    return {e["run_hint"]: e.get("section", "unknown")
            for e in json.loads(plan_path.read_text()) if "run_hint" in e}


def discover_episodes(episodes_root: Path, sections: set[str],
                      section_map: dict[str, str]) -> list[Path]:
    picked = []
    for p in sorted(episodes_root.glob("run*")):
        if not p.is_dir() or p.name in EXCLUDED_EPISODES:
            continue
        section = section_map.get(p.name, "unknown")
        if section in sections:
            picked.append(p)
        else:
            print(f"  (skipping {p.name}: section {section!r} not in {sorted(sections)})")
    return picked


def collect_samples(episode_dirs: list[Path], horizon: int, stride: int,
                    require_in_race: bool, target_shift: int = 1,
                    require_source: str | None = "human") -> list[ChunkSample]:
    """Chunks for training, **human-authored actions only** by default.

    `require_source` is not optional bookkeeping - it is a units guard.
    `extract_chunks` builds targets as `dyaw * DEG_PER_COUNT`, i.e. it
    assumes raw evdev counts, which is what a human recording stores. A
    live-agent recording stores commanded **deg/s** in the same field, so
    the same multiplication silently yields targets ~8x too small and in
    the wrong unit. Nothing raises; the run just trains on nonsense.

    Until now this was load-bearing on the section filter happening to
    exclude live episodes (they are absent from course_plan.json, so they
    land in section "unknown"). Takeover recordings make that accidental
    safety net wrong: they contain BOTH sources in one episode, and the
    human ticks are exactly the ones worth training on."""
    samples: list[ChunkSample] = []
    for ep in episode_dirs:
        try:
            _, _, ticks = read_episode(ep)
        except (KeyError, TypeError, FileNotFoundError) as e:
            # run1/run3/run4 predate schema amendments and no longer load —
            # a documented, accepted cost (PROJECT.md §6 Phase 1), not an error.
            print(f"  skipping {ep.name}: does not load ({type(e).__name__}: {e})")
            continue
        ep_samples = extract_chunks(ep, ticks, horizon, stride=stride,
                                    require_in_race=require_in_race,
                                    target_shift=target_shift,
                                    require_source=require_source)
        print(f"  {ep.name}: {len(ep_samples)} chunks from {len(ticks)} ticks")
        samples.extend(ep_samples)
    return samples


def predict_all(policy, holdout_ds, holdout_features: np.ndarray | None,
                device: str, batch_size: int) -> np.ndarray:
    """Kind-aware holdout prediction: frame models read images, vector
    models read the precomputed feature rows, hybrid reads both."""
    policy.eval()
    if policy.kind == "vector":
        return predict_vector(policy, holdout_features, device)
    loader = DataLoader(holdout_ds, batch_size=batch_size, shuffle=False, num_workers=2)
    preds = []
    with torch.no_grad():
        for batch in loader:
            if policy.kind == "hybrid":
                images, vecs = batch[0].to(device), batch[1].to(device)
                preds.append(policy(images, vecs).cpu().numpy())
            else:
                preds.append(policy(batch[0].to(device)).cpu().numpy())
    return np.concatenate(preds, axis=0)


def evaluate(policy, holdout_ds, holdout_samples: list[ChunkSample],
             holdout_features: np.ndarray | None, train_targets: np.ndarray,
             device: str, batch_size: int) -> dict:
    targets = np.stack([s.target for s in holdout_samples])
    prev_actions = np.stack([s.prev_action for s in holdout_samples])
    horizon = targets.shape[1]
    pred = predict_all(policy, holdout_ds, holdout_features, device, batch_size)
    rows = {
        "policy": chunk_metrics(pred, targets),
        "zero": chunk_metrics(baseline_zero(targets), targets),
        "repeat_prev": chunk_metrics(baseline_repeat_prev(prev_actions, horizon), targets),
        "train_mean": chunk_metrics(baseline_train_mean(train_targets, len(targets)), targets),
    }
    print(format_metrics_table(rows))
    return rows


def _stage_of(cache_dir: Path) -> str:
    """The stage a cache belongs to, from its directory name. Recorded in the
    checkpoint so `policy.live` can fly the policy against the detectors that
    produced its features rather than whatever the UI points at."""
    return (cache_dir.name if cache_dir.parent.name == "policy_cache"
            else default_stage())


#: Epoch budget per model kind - see the note where it is applied.
#:
#: vector: measured 2026-08-24 on run22 (smooth_l1, per-class, coherence
#: `area`). 75 is the knee - identical rmse AND amp_yaw to 100 for 25% less
#: time, while amplitude past it creeps only +0.04 over 200 further epochs
#: as rmse degrades steadily:
#:
#:     epochs   15     25     50     75    100    150    200    300
#:     rmse   0.765  0.764  0.772  0.777  0.776  0.789  0.794  0.808
#:     amp    0.47   0.54   0.60   0.63   0.63   0.64   0.66   0.67
#:
#: Lowest rmse is at 25 epochs, but amp 0.54 there flies as "timid" - which
#: is why the knee is read off amplitude, not rmse.
#:
#: frame/hybrid: still the inherited 8, NOT measured the same way. The
#: hybrid's own frozen-backbone curve peaks at epoch 10 and degrades after,
#: so more is actively worse for it (see docs/devlog.md 2026-08-24).
DEFAULT_EPOCHS = {"vector": 75, "frame": 8, "hybrid": 8}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--course-plan", type=Path, default=Path("data/course_plan.json"))
    ap.add_argument("--sections", nargs="+", default=["optimal"],
                    help="course_plan.json sections to train/eval on "
                         "(e.g. --sections optimal dirty for the old all-data behavior)")
    ap.add_argument("--add-episodes", nargs="*", default=None,
                    help="extra episodes to train on by name, bypassing the section "
                         "filter - for takeover recordings, which belong to no course "
                         "section. Only their human-authored chunks are used")
    ap.add_argument("--cap-course", default=None, metavar="COURSE:FRACTION",
                    help="cap one course's share of the --add-episodes pool, "
                         "e.g. wild_preserve_stalom:0.20. Recovery data skews "
                         "hard toward the course it was collected on, and that "
                         "course may also be the holdout - measured 2026-08-24, "
                         "wild_preserve_stalom was 45.4%% of recovery chunks AND "
                         "is run22. Applied before --add-weight; the surplus is "
                         "dropped, seeded by --seed")
    ap.add_argument("--add-weight", type=float, default=1.0,
                    help="oversample chunks from --add-episodes by this factor. "
                         "1.0 = plain mix; >1 upweights recovery demonstrations, "
                         "which are few and are the reason the takeover recording "
                         "exists. Fractional values are realised probabilistically")
    ap.add_argument("--train-episodes", nargs="*", default=None,
                    help="restrict training to these episodes (the holdout is "
                         "unaffected) - for learning curves")
    ap.add_argument("--holdout", nargs="+", default=DEFAULT_HOLDOUT,
                    help="episode names held out (intersected with the section selection)")
    ap.add_argument("--eval-only", type=Path, default=None,
                    help="skip training - load this checkpoint and score it on the "
                         "current selection's holdout (honest old-vs-new comparisons)")
    ap.add_argument("--eval-every", type=int, default=0,
                    help="also run the holdout table every N epochs (0 = only at end)")
    ap.add_argument("--model", choices=["frame", "vector", "hybrid"], default="frame",
                    help="frame = pixels only (A); vector = detections+telemetry only, "
                         "no pixels (B); hybrid = both (C)")
    ap.add_argument("--cache-dir", type=Path, default=default_cache_dir(),
                    help="detection cache from scripts/cache_detections.py (vector/hybrid)")
    ap.add_argument("--per-class", action="store_true",
                    help="separate current/next detection blocks (needs a cache v3 with "
                         "classed boxes - scripts/hybrid/cache_detections.py)")
    ap.add_argument("--topk", type=int, default=0, help="YOLO box slots in the feature vector")
    ap.add_argument("--use-uv-rate", action=argparse.BooleanOptionalAction, default=True,
                    help="one-step screen velocity; on by default (measured), "
                         "--no-use-uv-rate to ablate")
    ap.add_argument("--lean-telemetry", action="store_true",
                    help="drop the two telemetry columns measured to carry no "
                         "information (2026-08-25): `is_flying` duplicates "
                         "`is_gliding` on 100%% of frames, `telem_ok` is "
                         "constant. 21-d becomes 19-d. `is_falling` is kept - "
                         "rare at 0.57%% but it is the terrain signal")
    ap.add_argument("--facing-rate", action="store_true",
                    help="measured yaw rate from telemetry `facing` deltas (+ a "
                         "present flag). NOT absolute facing - that is course "
                         "memorisation. The delta is proprioception: without it "
                         "the policy is open-loop on its own actions and cannot "
                         "perceive a wall slide, or turn radius changing with speed")
    ap.add_argument("--consensus", action="store_true",
                    help="fuse YOLO and the trained head as two independent "
                         "observers instead of YOLO-first-else-head. Adds a "
                         "per-stream `agree` flag and replaces the raw "
                         "detector confidence with a calibrated one, since "
                         "the head's is capped at 0.599 by construction while "
                         "YOLO's median is 0.895. Measured on run21-25: the "
                         "head is the ONLY source on 41%% of `next` slots, and "
                         "cross-detector class correction moves the target on "
                         "2.9%% of `current` / 6.8%% of `next` slots where YOLO "
                         "had labelled the ring wrong")
    ap.add_argument("--scale-rate", action="store_true",
                    help="apparent-size block per stream: scale, its relative "
                         "growth rate, the time-to-contact tau = 1/g, and a "
                         "present flag. Raw ring SIZE is excluded from this "
                         "feature set because a half-visible ring reads small "
                         "without being far - but that bias CANCELS in tau, "
                         "which divides size by its own rate. Tau is also the "
                         "timing quantity the close-range and overspin "
                         "failures need. Implausible jumps are rejected, not "
                         "clipped, so a ring switch cannot masquerade as a "
                         "maximal closing rate")
    ap.add_argument("--use-source", action="store_true")
    ap.add_argument("--no-telemetry-features", action="store_true")
    ap.add_argument("--feature-history", type=int, default=1,
                    help="base vectors stacked per sample (oldest->newest)")
    ap.add_argument("--yolo-conf", type=float, default=0.25)
    ap.add_argument("--coherence-stickiness", type=float, default=0.0,
                    help="bias the `current` selection toward last tick's ring. "
                         "0 disables (default). Measured: `area` selection jumps "
                         "ring on 26-31%% of frames whose top two candidates are "
                         "within 25%% area; 0.25 takes that to 4-10%%")
    ap.add_argument("--coherence-select", default="area",
                    help="frame-coherence selector (mountnav.perception.coherence): "
                         "area | conf | head | area_head, or '' to disable the pass. "
                         "Default `area`; pass '' for the pre-2026-08-24 behaviour, "
                         "which is the A/B this flag exists for")
    ap.add_argument("--out", type=Path, default=Path("data/models/mvp/policy_resnet18_h8.pt"))
    ap.add_argument("--horizon", type=int, default=8,
                    help="chunk length in ticks (~21ms each at recording rate)")
    ap.add_argument("--stride", type=int, default=2,
                    help="observation-tick step between training samples")
    ap.add_argument("--target-shift", type=int, default=1,
                    help="chunk starts at tick t+shift (1 = causal minimum; larger "
                         "values probe the human reaction lag - timing program #2)")
    ap.add_argument("--epochs", type=int, default=None,
                    help=f"default depends on the model: {DEFAULT_EPOCHS}. Epoch "
                         "count is what drives the amplitude ratio - an undertrained "
                         "chunk policy hedges toward the mean. The frame/hybrid "
                         "default of 8 is inherited, NOT measured")
    ap.add_argument("--loss", choices=["mse", "l1", "smooth_l1"], default="smooth_l1",
                    help="MSE on an action chunk is mean-seeking; ACT/ALOHA use L1 to "
                         "avoid collapsing a multimodal chunk onto its average. "
                         "Measured on run22 (2026-08-24): the loss does NOT set the "
                         "amplitude ratio - epochs do - but it decides how long you "
                         "can train before RMSE degrades. mse goes 0.794 -> 0.814 -> "
                         "0.892 over 8/100/300 epochs; smooth_l1 holds 0.793 -> 0.790, "
                         "so it is the one that survives long enough to stop hedging")
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--input-hw", type=int, nargs=2, default=list(DEFAULT_INPUT_HW),
                    metavar=("H", "W"))
    ap.add_argument("--no-pretrained", action="store_true",
                    help="ImageNet-init off (from-scratch ablation)")
    ap.add_argument("--vec-embed", type=int, default=None,
                    help="hybrid only: width of the vector branch before the "
                         f"concat (default {HybridPolicy.VEC_EMBED}), against "
                         "the backbone's 512. The fusion balance knob - raise "
                         "it to weight detections more heavily against pixels")
    ap.add_argument("--img-embed", type=int, default=None,
                    help="hybrid only: bottleneck the backbone's 512-d output "
                         "to this width before the concat (default: no "
                         "bottleneck). Measured 2026-08-24: the hybrid "
                         "memorises even with the trunk frozen, so the 512-d "
                         "embedding is the capacity to cut. Predicts: a "
                         "narrower image branch should reach the vector "
                         "policy's amplitude WITHOUT its RMSE degrading")
    ap.add_argument("--gate-detections", action="store_true",
                    help="hybrid only: zero the image branch on frames that "
                         "have a current detection, so pixels contribute only "
                         "when detection is lost. Measured 2026-08-24: pixel "
                         "influence and ring-tracking fidelity are inversely "
                         "related (92.6%% -> 75.5%%), while the same branch is "
                         "the BEST input on no-detection frames (0.891 vs "
                         "1.068). Gating routes each branch to the regime it "
                         "wins in. Costs the image branch ~87%% of its "
                         "training samples")
    ap.add_argument("--gate-alpha", type=float, default=0.0,
                    help="fraction of the image branch that survives when a "
                         "ring IS detected. 0.0 = hard gate (default, image "
                         "fully off), 0.3 = 30%% passes through, 1.0 = no "
                         "gating. A hard zero lets one false detection blank "
                         "vision for that tick")
    ap.add_argument("--drop-cols", nargs="+", default=None, metavar="NAME",
                    help="hybrid only: ablate these feature columns by name, "
                         "e.g. `--drop-cols cur.fresh` or `--drop-cols nxt.*` "
                         "for the whole `next` detection block. Names come "
                         "from mountnav.policy.features.column_names; a "
                         "pattern matching nothing is an error, not a no-op. "
                         "Implemented as zeroing before the vector encoder, "
                         "so `cur.fresh` can be dropped as an INPUT while "
                         "still serving as the image gate's multiplier - "
                         "removing it from the row would silently disable "
                         "gating instead")
    ap.add_argument("--scale-cols", nargs="+", default=None, metavar="NAME:FACTOR",
                    help="hybrid only: multiply these feature columns by a "
                         "factor before the vector encoder, e.g. "
                         "`--scale-cols nxt.*:0.5`. The continuous form of "
                         "--drop-cols. Measured live 2026-08-25: removing the "
                         "`next` block outright does not delete next-ring "
                         "information, it REROUTES it through the image branch "
                         "(the gate opens when cur.fresh is 0), so turning the "
                         "block down keeps a detection-based signal where "
                         "removal handed the frame to pixels")
    ap.add_argument("--gate-any", action="store_true",
                    help="hybrid only: gate the image branch on ANY ring being "
                         "detected (current OR next) rather than the current "
                         "ring alone. Measured 2026-08-25: 43.2%% of the frames "
                         "where the gate currently opens DO have a next-ring "
                         "detection, so the image branch takes over on 7.4%% of "
                         "all frames while a usable detection sits unused")
    ap.add_argument("--freeze-backbone", action="store_true",
                    help="hybrid only: train the head over a frozen ResNet "
                         "(BatchNorm held in eval too). The first hybrid "
                         "overfit hard - train_mse 0.046 against the vector "
                         "policy's 0.52 - and a frozen backbone is also what "
                         "the perception stack already does with DINOv2")
    ap.add_argument("--no-require-in-race", action="store_true",
                    help="also train on pre/post-race ticks")
    ap.add_argument("--num-workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    # Measured on run22 (2026-08-24), vector model, 6552 train chunks:
    #
    #   loss       epochs   rmse     amp_yaw
    #   mse             8   0.7937      0.40
    #   mse           100   0.8142      0.67
    #   mse           300   0.8922      0.77
    #   smooth_l1       8   0.7932      0.35
    #   smooth_l1     100   0.7899      0.59     <- default
    #
    # The amplitude ratio rises monotonically with epochs under BOTH losses:
    # the hedging that made this policy lose to `repeat_prev` is
    # under-training, not the loss function. What the loss decides is how far
    # you can push epochs before RMSE degrades - which is why the pair matters
    # and neither knob is meaningful alone. The old flat default of 8 came from
    # the ResNet frame policy and silently under-trained the MLP.
    #
    # NOTE the frame/hybrid entry is inherited, not measured - those models
    # have their own epoch/amplitude curve and nobody has run it.
    if args.epochs is None:
        args.epochs = DEFAULT_EPOCHS[args.model]

    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    input_hw = tuple(args.input_hw)

    section_map = load_sections(args.course_plan)
    episodes = discover_episodes(args.episodes_root, set(args.sections), section_map)
    holdout_names = set(args.holdout)
    train_eps = [p for p in episodes if p.name not in holdout_names]
    # `--train-episodes` is applied AFTER `--add-episodes` (below), not before:
    # takeover recordings belong to no section, so filtering first rejected
    # every one of them and made "train on recovery frames only" impossible
    # (2026-08-24).
    restrict = set(args.train_episodes) if args.train_episodes else None
    # Takeover recordings sit outside the section scheme on purpose: they are
    # not demonstrations of a course, they are corrections in the states this
    # policy actually failed in, so they belong to no section and are added by
    # name. `collect_samples` keeps only their `source="human"` chunks, which
    # is exactly the corrective signal - the policy-flown stretches around
    # them are dropped.
    for name in args.add_episodes or []:
        path = args.episodes_root / name
        if not (path / "manifest.json").exists():
            raise SystemExit(f"--add-episodes: no episode at {path}")
        if name in holdout_names or any(p.name == name for p in train_eps):
            continue
        train_eps.append(path)

    if restrict is not None:
        # learning-curve support: restrict training while leaving the holdout
        # untouched, so every point on the curve is scored on identical samples
        missing = restrict - {p.name for p in train_eps}
        if missing:
            raise SystemExit(f"--train-episodes not in the selection: {sorted(missing)}")
        train_eps = [p for p in train_eps if p.name in restrict]
    # Holdout is resolved against every episode on disk, not just the
    # section-filtered ones (2026-08-24). Takeover recordings sit outside the
    # section scheme, so `--sections clean --holdout dag_vakthros` used to
    # silently find nothing. They are the ONLY episodes containing genuine
    # ring-loss: run22's no-detection frames top out at 0.21s of lost ring
    # (detector flicker), while a takeover recording reaches 2.0s - so a
    # recovery holdout can only come from one of these.
    holdout_eps = [p for p in episodes if p.name in holdout_names]
    for name in sorted(holdout_names - {p.name for p in holdout_eps}):
        path = args.episodes_root / name
        if (path / "manifest.json").exists():
            holdout_eps.append(path)
        else:
            raise SystemExit(f"--holdout: no episode at {path}")
    print(f"sections: {args.sections}")
    print(f"train episodes ({len(train_eps)}): {[p.name for p in train_eps]}")
    print(f"holdout episodes ({len(holdout_eps)}): {[p.name for p in holdout_eps]}")

    require_in_race = not args.no_require_in_race
    print("extracting train chunks:")
    train_samples = collect_samples(train_eps, args.horizon, args.stride, require_in_race,
                                    args.target_shift)
    print("extracting holdout chunks:")
    holdout_samples = collect_samples(holdout_eps, args.horizon, args.stride, require_in_race,
                                      args.target_shift)
    # DAgger weighting (2026-08-24). Recovery chunks are the whole point of a
    # takeover recording and there are few of them, so at weight 1 they are a
    # rounding error in the objective - the same reason the policy hedges on
    # no-detection frames (21% of data, near-zero conditional mean, so the
    # loss-optimal output there is "fly straight").
    #
    # Implemented as OVERSAMPLING rather than a per-sample loss weight: it is
    # equivalent in expectation, needs no change to three separate training
    # paths, and keeps the loss function honest. Fractional weights are
    # realised probabilistically, seeded so a run is reproducible.
    # Cap one course's share of the takeover pool (2026-08-24). Recovery data
    # is heavily skewed toward the course it was collected on - measured,
    # `wild_preserve_stalom` is 45.4% of all recovery chunks - and that course
    # is also the policy HOLDOUT (run22). Training on it unmodified turns the
    # holdout into partly-seen data. Capping keeps the course represented
    # without letting it dominate, and leaves the rest unused.
    if args.add_episodes and args.cap_course:
        course, _, frac_s = args.cap_course.partition(":")
        frac = float(frac_s)
        from mountnav.recorder.plan import load_plan as _load_plan
        reg = {e.run_hint: e.course for e in _load_plan()}
        added = {str(args.episodes_root / n) for n in args.add_episodes}
        base = [s_ for s_ in train_samples if s_.episode_dir not in added]
        pool = [s_ for s_ in train_samples if s_.episode_dir in added]
        hit = [s_ for s_ in pool if reg.get(Path(s_.episode_dir).name) == course]
        rest = [s_ for s_ in pool if reg.get(Path(s_.episode_dir).name) != course]
        keep_n = round(len(rest) * frac / (1.0 - frac)) if frac < 1.0 else len(hit)
        rng = np.random.default_rng(args.seed)
        keep = ([hit[i] for i in rng.permutation(len(hit))[:keep_n]]
                if keep_n < len(hit) else hit)
        train_samples = base + rest + keep
        got = len(keep) / max(len(rest) + len(keep), 1)
        print(f"cap-course {course} <= {frac:.0%}: kept {len(keep)} of {len(hit)} "
              f"({len(hit)-len(keep)} unused) -> takeover pool "
              f"{len(rest)+len(keep)}, {course} = {got:.1%}")

    if args.add_episodes and args.add_weight != 1.0:
        added = {str(args.episodes_root / n) for n in args.add_episodes}
        base = [smp for smp in train_samples if smp.episode_dir not in added]
        extra = [smp for smp in train_samples if smp.episode_dir in added]
        reps, frac = divmod(args.add_weight, 1.0)
        rng = np.random.default_rng(args.seed)
        weighted = extra * int(reps)
        if frac:
            weighted += [smp for smp in extra if rng.random() < frac]
        train_samples = base + weighted
        print(f"add-weight {args.add_weight}: {len(extra)} recovery chunks -> "
              f"{len(weighted)} ({len(base)} base) = {len(train_samples)} total")

    print(f"total: {len(train_samples)} train / {len(holdout_samples)} holdout chunks")
    if not train_samples or not holdout_samples:
        raise SystemExit("no chunks extracted — check gating flags / episode data")

    train_targets = np.stack([s.target for s in train_samples])

    def build_features(cfg: FeatureConfig, mean: np.ndarray | None = None,
                       std: np.ndarray | None = None):
        """Feature rows for train+holdout samples; normalization fit on the
        train episodes unless given (eval-only re-applies stored stats)."""
        all_eps = [str(p) for p in train_eps + holdout_eps]
        mats, cont_mask = build_episode_matrices(all_eps, cfg, args.cache_dir)
        if mean is None:
            mean, std = fit_normalization({str(p): mats[str(p)] for p in train_eps},
                                          cont_mask)
        mats = normalize_all(mats, mean, std)
        return (assemble_features(train_samples, mats, cfg),
                assemble_features(holdout_samples, mats, cfg), mean, std)

    if args.eval_only is not None:
        policy = load_policy(args.eval_only).to(device)
        print(f"loaded -> {args.eval_only} (kind={policy.kind}, skipped training)")
        holdout_features = None
        holdout_ds = ChunkDataset(holdout_samples, input_hw)
        if policy.kind != "frame":
            cfg = FeatureConfig.from_dict(policy.meta["feature_config"])
            mean = np.array(policy.meta["norm_mean"], dtype=np.float32)
            std = np.array(policy.meta["norm_std"], dtype=np.float32)
            _, holdout_features, _, _ = build_features(cfg, mean, std)
            if policy.kind == "hybrid":
                holdout_ds = HybridChunkDataset(holdout_samples, holdout_features,
                                                tuple(policy.input_hw))
        print("\nholdout evaluation, degrees:")
        evaluate(policy, holdout_ds, holdout_samples, holdout_features, train_targets,
                 device, args.batch_size)
        return

    feature_cfg = None
    train_features = holdout_features = norm_mean = norm_std = None
    if args.model in ("vector", "hybrid"):
        feature_cfg = FeatureConfig(yolo_conf=args.yolo_conf, use_uv_rate=args.use_uv_rate,
                                    topk=args.topk, use_source=args.use_source,
                                    use_telemetry=not args.no_telemetry_features,
                                    history=args.feature_history,
                                    per_class=args.per_class,
                                    coherence_select=args.coherence_select,
                                    coherence_stickiness=args.coherence_stickiness,
                                    lean_telemetry=args.lean_telemetry,
                                    use_facing_rate=args.facing_rate,
                                    use_scale=args.scale_rate,
                                    use_consensus=args.consensus)
        train_features, holdout_features, norm_mean, norm_std = build_features(feature_cfg)
        print(f"feature dim: {train_features.shape[1]}  ({feature_cfg})")

    if args.model == "vector":
        holdout_ds = None
        policy = train_vector_policy(train_features, train_targets, horizon=args.horizon,
                                     hidden=args.hidden, epochs=args.epochs, lr=args.lr,
                                     weight_decay=args.weight_decay, seed=args.seed,
                                     loss=args.loss,
                                     device=device, verbose=True)
    else:
        if args.model == "hybrid":
            train_ds = HybridChunkDataset(train_samples, train_features, input_hw)
            holdout_ds = HybridChunkDataset(holdout_samples, holdout_features, input_hw)
            gate_col = -1
            if args.gate_detections:
                # the current stream's `fresh` flag: block offset + 2
                # (u_last, v_last, fresh, age_s). With per_class off there is
                # one pooled stream at 0 whose class key is None - that stream
                # IS the current detection.
                offsets = dict(stream_columns(feature_cfg))
                base = offsets.get(CURRENT, offsets.get(None, 0))
                gate_col = base + 2
                print(f"detection gating ON: image branch zeroed when column "
                      f"{gate_col} (current `fresh`) is 1")
            vec_scale: tuple[tuple[int, float], ...] = ()
            if args.scale_cols:
                names_all = column_names(feature_cfg)
                pairs = []
                for spec in args.scale_cols:
                    if ":" not in spec:
                        raise SystemExit(f"--scale-cols {spec!r} must be NAME:FACTOR")
                    pat, factor = spec.rsplit(":", 1)
                    for c in resolve_columns(feature_cfg, [pat]):
                        pairs.append((c, float(factor)))
                vec_scale = tuple(pairs)
                print(f"input scaling: {[(names_all[c], f) for c, f in vec_scale]}")

            gate_cols: tuple[int, ...] = ()
            if args.gate_any and args.gate_detections:
                offs = dict(stream_columns(feature_cfg))
                gate_cols = tuple(sorted(b + 2 for b in offs.values()))
                names_all = column_names(feature_cfg)
                print(f"gate-any ON: image zeroed when ANY of "
                      f"{[names_all[c] for c in gate_cols]} is 1")

            vec_drop: tuple[int, ...] = ()
            if args.drop_cols:
                vec_drop = tuple(resolve_columns(feature_cfg, args.drop_cols))
                names = column_names(feature_cfg)
                print(f"input ablation: zeroing {len(vec_drop)} column(s) into the "
                      f"vector encoder: {[names[c] for c in vec_drop]}")
                if gate_col in vec_drop:
                    print(f"  note: column {gate_col} ({names[gate_col]}) is the gate "
                          f"multiplier and STILL gates the image branch; only its "
                          f"path into the MLP is removed")
            policy = HybridPolicy(input_dim=train_features.shape[1], horizon=args.horizon,
                                  hidden=args.hidden, pretrained=not args.no_pretrained,
                                  input_hw=input_hw, vec_embed=args.vec_embed,
                                  img_embed=args.img_embed, gate_col=gate_col,
                                  gate_alpha=args.gate_alpha,
                                  freeze_backbone=args.freeze_backbone,
                                  vec_drop=vec_drop, vec_scale=vec_scale,
                                  gate_cols=gate_cols).to(device)
        else:
            train_ds = ChunkDataset(train_samples, input_hw)
            holdout_ds = ChunkDataset(holdout_samples, input_hw)
            policy = ChunkPolicy(horizon=args.horizon, hidden=args.hidden,
                                 pretrained=not args.no_pretrained,
                                 input_hw=input_hw).to(device)
        loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True,
                            num_workers=args.num_workers, drop_last=True)
        # only the trainable parameters: a frozen backbone must not appear in
        # the optimizer, or weight decay would keep shrinking weights that
        # receive no gradient
        trainable = [q for q in policy.parameters() if q.requires_grad]
        optimizer = torch.optim.Adam(trainable, lr=args.lr,
                                     weight_decay=args.weight_decay)
        # same axis as the vector path: MSE on an action chunk is
        # mean-seeking, and the amplitude collapse it causes is not specific
        # to the pixel-free model
        loss_fn = {"mse": torch.nn.MSELoss, "l1": torch.nn.L1Loss,
                   "smooth_l1": torch.nn.SmoothL1Loss}[args.loss]()

        for epoch in range(args.epochs):
            policy.train()
            t0 = time.perf_counter()
            total, n_batches = 0.0, 0
            for batch in loader:
                optimizer.zero_grad()
                if args.model == "hybrid":
                    out = policy(batch[0].to(device), batch[1].to(device))
                else:
                    out = policy(batch[0].to(device))
                loss = loss_fn(out, batch[-1].to(device))
                loss.backward()
                optimizer.step()
                total += loss.item()
                n_batches += 1
            dt = time.perf_counter() - t0
            print(f"epoch {epoch + 1}/{args.epochs}  train_mse={total / max(n_batches, 1):.4f}  "
                  f"({dt:.1f}s)")
            if args.eval_every > 0 and (epoch + 1) % args.eval_every == 0 and \
                    epoch + 1 < args.epochs:
                print(f"holdout at epoch {epoch + 1}:")
                evaluate(policy, holdout_ds, holdout_samples, holdout_features,
                         train_targets, device, args.batch_size)

    print("\nholdout evaluation (episodes never seen during training), degrees:")
    evaluate(policy, holdout_ds, holdout_samples, holdout_features, train_targets,
             device, args.batch_size)

    meta = {
        "model": args.model, "sections": args.sections,
        "train_episodes": [p.name for p in train_eps],
        "holdout_episodes": [p.name for p in holdout_eps],
        "n_train_chunks": len(train_samples), "n_holdout_chunks": len(holdout_samples),
        "horizon": args.horizon, "stride": args.stride,
        "target_shift": args.target_shift, "epochs": args.epochs,
        "lr": args.lr, "weight_decay": args.weight_decay, "batch_size": args.batch_size,
        "pretrained": not args.no_pretrained, "require_in_race": require_in_race,
        "loss": args.loss,
        "seed": args.seed, "stage": _stage_of(args.cache_dir), "trained_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git_sha": git_sha(),
    }
    if feature_cfg is not None:
        meta["feature_config"] = feature_cfg.to_dict()
        # normalization belongs to the FEATURE config, not to one model kind:
        # every vector/hybrid policy needs it at load time. It briefly sat in
        # the hybrid-only branch below (2026-08-24) and every vector policy
        # trained in that window was unloadable - KeyError 'norm_mean'.
        meta["norm_mean"] = [float(v) for v in norm_mean]
        meta["norm_std"] = [float(v) for v in norm_std]
    if args.model == "hybrid":
        meta["vec_embed"] = policy.vec_embed
        meta["img_embed"] = policy.img_embed
        meta["gate_col"] = policy.gate_col
        meta["vec_drop"] = list(policy.vec_drop)
        meta["vec_scale"] = [list(pair) for pair in policy.vec_scale]
        meta["gate_cols"] = list(policy.gate_cols)
        meta["vec_drop_names"] = [column_names(feature_cfg)[c] for c in policy.vec_drop]
        meta["gate_alpha"] = policy.gate_alpha
        meta["freeze_backbone"] = policy.freeze_backbone
    args.out.parent.mkdir(parents=True, exist_ok=True)
    save_policy(policy, args.out, meta=meta)
    print(f"saved -> {args.out}")
    print(f"meta: {meta}")


if __name__ == "__main__":
    main()
