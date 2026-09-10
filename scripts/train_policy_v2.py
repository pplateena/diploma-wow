#!/usr/bin/env python3
"""Train a hybrid policy on perception_v2 detections.

A separate script from `train_policy.py` on purpose. That one carries ~20
`FeatureConfig` flags because in v1 the feature vector was defined by which
perception behaviours were switched on — `--consensus`, `--dedupe-ios`,
`--coherence-select`, `--scale-rate`. None of those exist any more: perception
decides, `emit.py` records the decision, and the vector is just a list of
column names. So the whole surface collapses to three things:

    --spec / --columns    what the vector IS      (a list of strings)
    --gate / --gate-alpha how pixels are gated    (columns resolved BY NAME)
    --detections          which decision set      (a variant directory)

    # the 2 x 2 x 3 round
    .venv/bin/python -u scripts/train_policy_v2.py \
        --spec WITH_PASSAGE --gate any --gate-alpha 0.1 \
        --detections density_lb050_p098_pk050_cur020_nex040 \
        --out data/models/hybrid/policies/v2_pass_any_mid.pt

    # arbitrary vector, no code change
    .venv/bin/python -u scripts/train_policy_v2.py \
        --columns cur.uv.0 cur.uv.1 cur.present '@facing_rate' ...

Hybrid only. `frame` needs no vector and `vector` is not what this generation
is testing; both remain in `train_policy.py`.

Episode selection, chunk extraction, DAgger weighting and holdout scoring are
imported from `train_policy.py` rather than reimplemented — they are not
v1-specific, and a second copy would drift. In particular `collect_samples`
carries the `require_source="human"` units guard, which silently trains on
nonsense if it is ever lost (a live recording stores deg/s where a human
recording stores evdev counts).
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from train_policy import (                                        # noqa: E402
    collect_samples, discover_episodes, evaluate, load_sections,
)

from mountnav.policy import features_v2                           # noqa: E402
from mountnav.policy.dataset import DEFAULT_INPUT_HW, HybridChunkDataset
from mountnav.policy.model import HybridPolicy, save_policy
from mountnav.policy.training_v2 import (
    GATES, assemble_features, build_episode_matrices, detections_dir,
    fit_normalization, gate_columns, normalize_all,
)
from mountnav.recorder.session import git_sha

#: Named specs from `features_v2`. `--columns` overrides.
SPECS = {name: getattr(features_v2, name)
         for name in ("MINIMAL", "WITH_PASSAGE", "LIKE_V1", "LIVE_BASELINE")}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    # ---- what the vector is
    ap.add_argument("--spec", default="WITH_PASSAGE", choices=sorted(SPECS))
    ap.add_argument("--columns", nargs="+", default=None,
                    help="explicit column list, overriding --spec")
    ap.add_argument("--add-columns", nargs="*", default=[],
                    help="append to the chosen spec (e.g. the recency columns "
                         "a sliding gate reads, so both gate arms share one vector)")
    ap.add_argument("--history", type=int, default=1)
    # ---- how pixels are gated
    ap.add_argument("--gate", default="any", choices=sorted(GATES))
    ap.add_argument("--gate-alpha", type=float, default=0.1,
                    help="image multiplier when a ring IS detected. 0.0 = pixels "
                         "fully off, 0.1 = 10%% survives. Offline prefers 0.0 "
                         "(+0.081 rmse at 0.1) and live prefers 0.1 — the metric "
                         "scores frames where the ring is visible, which is "
                         "exactly where passthrough does not matter")
    ap.add_argument("--tau", type=float, default=0.30,
                    help="sliding gate decay constant, seconds")
    # ---- which detections
    ap.add_argument("--detections", default="density_lb050_p098_pk050_cur020_nex040")
    ap.add_argument("--stage", default="hybrid")
    # ---- data (defaults match the generation this round compares against)
    ap.add_argument("--episodes-root", type=Path, default=Path("data/episodes"))
    ap.add_argument("--course-plan", type=Path, default=Path("data/course_plan.json"))
    ap.add_argument("--sections", nargs="+", default=["clean"])
    ap.add_argument("--add-episodes", nargs="*", default=None)
    ap.add_argument("--add-weight", type=float, default=4.0)
    ap.add_argument("--cap-course", action="append", default=None,
                    metavar="COURSE[+COURSE...]:FRACTION",
                    help="cap a course's share of the takeover pool. Several "
                         "courses joined by '+' share ONE budget, which is the "
                         "form the question usually takes: measured 2026-08-26, "
                         "vakthros_ascent (31.6%%) and river_rapids (11.6%%) are "
                         "43.2%% of all takeover chunks between them, and it is "
                         "their COMBINED share that matters because they are the "
                         "courses the holdout came from. Repeatable for "
                         "independent budgets; each is applied in turn against "
                         "the pool the previous one left")
    ap.add_argument("--holdout", nargs="+", required=True)
    ap.add_argument("--horizon", type=int, default=8)
    ap.add_argument("--stride", type=int, default=2)
    ap.add_argument("--target-shift", type=int, default=1)
    ap.add_argument("--no-require-in-race", action="store_true")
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
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--num-workers", type=int, default=4)
    ap.add_argument("--eval-every", type=int, default=0)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    # ---- the vector
    cols = tuple(args.columns) if args.columns else SPECS[args.spec]
    cols = cols + tuple(c for c in args.add_columns if c not in cols)
    spec = features_v2.FeatureSpec(columns=cols, history=args.history)
    for complaint in spec.validate():
        print(f"  WARNING: {complaint}")
    det_dir = detections_dir(args.detections, args.stage)
    gate_cols = gate_columns(spec, args.gate, args.tau)

    print(f"spec {args.spec if not args.columns else 'custom'}: "
          f"{spec.base_dim} columns x history {spec.history} = {spec.dim}")
    for c, cont in zip(spec.columns, spec.continuous_mask()):
        mark = "GATE" if c in [spec.columns[i] for i in gate_cols] else ""
        print(f"    {c:24s} {'quantity' if cont else 'flag    '} {mark}")
    print(f"gate {args.gate!r} alpha={args.gate_alpha} "
          f"-> columns {[spec.columns[i] for i in gate_cols] or 'none (ungated)'}")
    print(f"detections: {det_dir}")
    if not det_dir.exists():
        raise SystemExit(f"no detection set at {det_dir}")

    # ---- episodes (identical selection to train_policy.py, so the two
    # generations are trained on the same data and differ only in perception)
    section_map = load_sections(args.course_plan)
    episodes = discover_episodes(args.episodes_root, set(args.sections), section_map)
    for name in args.add_episodes or []:
        p = args.episodes_root / name
        if not (p / "manifest.json").exists():
            raise SystemExit(f"--add-episodes: no episode at {p}")
        if p not in episodes:
            episodes.append(p)
    holdout_names = set(args.holdout)
    train_eps = [p for p in episodes if p.name not in holdout_names]
    holdout_eps = [p for p in episodes if p.name in holdout_names]
    for name in sorted(holdout_names - {p.name for p in holdout_eps}):
        p = args.episodes_root / name
        if not (p / "manifest.json").exists():
            raise SystemExit(f"--holdout: no episode at {p}")
        holdout_eps.append(p)
    print(f"train {len(train_eps)} / holdout {len(holdout_eps)} episodes")

    require_in_race = not args.no_require_in_race
    print("extracting train chunks:")
    train_samples = collect_samples(train_eps, args.horizon, args.stride,
                                    require_in_race, args.target_shift)
    print("extracting holdout chunks:")
    holdout_samples = collect_samples(holdout_eps, args.horizon, args.stride,
                                      require_in_race, args.target_shift)

    if args.add_episodes and args.cap_course:
        from mountnav.recorder.plan import load_plan
        reg = {e.run_hint: e.course for e in load_plan()}
        added = {str(args.episodes_root / n) for n in args.add_episodes}
        base = [s for s in train_samples if s.episode_dir not in added]
        pool = [s for s in train_samples if s.episode_dir in added]
        rng = np.random.default_rng(args.seed)
        unknown = {Path(s.episode_dir).name for s in pool
                   if Path(s.episode_dir).name not in reg}
        if unknown:
            # a course the plan does not know can never be capped, and would
            # silently sit outside every budget
            print(f"  WARNING {len(unknown)} takeover episode(s) have no course "
                  f"in course_plan.json and are exempt from every cap: "
                  f"{sorted(unknown)[:4]}")
        for cap_spec in args.cap_course:      # NOT `spec` — that is the FeatureSpec
            names, _, frac_s = cap_spec.rpartition(":")
            group = {c for c in names.split("+") if c}
            frac = float(frac_s)
            if not group:
                raise SystemExit(f"--cap-course {cap_spec!r} names no course")
            hit = [s for s in pool if reg.get(Path(s.episode_dir).name) in group]
            rest = [s for s in pool if reg.get(Path(s.episode_dir).name) not in group]
            # the budget is a share of the POST-cap pool, so solve
            # keep/(keep+rest) = frac  ->  keep = rest*frac/(1-frac)
            keep_n = round(len(rest) * frac / (1.0 - frac)) if frac < 1.0 else len(hit)
            keep = ([hit[i] for i in rng.permutation(len(hit))[:keep_n]]
                    if keep_n < len(hit) else hit)
            share_before = len(hit) / max(len(pool), 1)
            pool = rest + keep
            share_after = len(keep) / max(len(pool), 1)
            print(f"cap-course {'+'.join(sorted(group))} <= {frac:.0%}: "
                  f"{share_before:.1%} -> {share_after:.1%}, kept "
                  f"{len(keep)}/{len(hit)} ({len(hit)-len(keep)} unused)")
        train_samples = base + pool

    if args.add_episodes and args.add_weight != 1.0:
        added = {str(args.episodes_root / n) for n in args.add_episodes}
        base = [s for s in train_samples if s.episode_dir not in added]
        extra = [s for s in train_samples if s.episode_dir in added]
        reps, frac = divmod(args.add_weight, 1.0)
        rng = np.random.default_rng(args.seed)
        weighted = extra * int(reps)
        if frac:
            weighted += [s for s in extra if rng.random() < frac]
        train_samples = base + weighted
        print(f"add-weight {args.add_weight}: {len(extra)} -> {len(weighted)} "
              f"recovery chunks ({len(base)} base)")

    print(f"total: {len(train_samples)} train / {len(holdout_samples)} holdout chunks")
    if not train_samples or not holdout_samples:
        raise SystemExit("no chunks extracted")
    train_targets = np.stack([s.target for s in train_samples])

    # ---- features
    t0 = time.perf_counter()
    mats = build_episode_matrices([str(p) for p in train_eps + holdout_eps],
                                  spec, det_dir)
    mean, std = fit_normalization({str(p): mats[str(p)] for p in train_eps}, spec)
    mats = normalize_all(mats, mean, std)
    train_features = assemble_features(train_samples, mats, spec)
    holdout_features = assemble_features(holdout_samples, mats, spec)
    print(f"features {train_features.shape} built in {time.perf_counter()-t0:.1f}s")
    # the gate reads these columns raw; if normalization touched them the
    # multiplier is meaningless, so check the built matrix rather than trust it
    for i in gate_cols:
        col = train_features[:, i]
        if col.min() < -1e-6 or col.max() > 1 + 1e-6:
            raise SystemExit(f"gate column {spec.columns[i]!r} left [0,1] after "
                             f"normalization: min {col.min():.3f} max {col.max():.3f}")
    if gate_cols:
        opens = float(np.max(train_features[:, list(gate_cols)], axis=1).mean())
        print(f"gate: mean presence {opens:.3f} -> mean image multiplier "
              f"{1 - (1 - args.gate_alpha) * opens:.3f}")

    input_hw = tuple(DEFAULT_INPUT_HW)
    train_ds = HybridChunkDataset(train_samples, train_features, input_hw)
    holdout_ds = HybridChunkDataset(holdout_samples, holdout_features, input_hw)
    policy = HybridPolicy(input_dim=train_features.shape[1], horizon=args.horizon,
                          hidden=args.hidden, input_hw=input_hw,
                          vec_embed=args.vec_embed, img_embed=args.img_embed,
                          gate_col=-1, gate_cols=gate_cols,
                          gate_alpha=args.gate_alpha,
                          freeze_backbone=args.freeze_backbone).to(device)

    loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True,
                        num_workers=args.num_workers, drop_last=True)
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
            loss.backward()
            optimizer.step()
            total += loss.item()
            n += 1
        print(f"epoch {epoch+1}/{args.epochs}  train_mse={total/max(n,1):.4f}  "
              f"({time.perf_counter()-t0:.1f}s)", flush=True)
        if args.eval_every and (epoch + 1) % args.eval_every == 0 \
                and epoch + 1 < args.epochs:
            evaluate(policy, holdout_ds, holdout_samples, holdout_features,
                     train_targets, device, args.batch_size)

    print("\nholdout evaluation (episodes never seen during training), degrees:")
    rows = evaluate(policy, holdout_ds, holdout_samples, holdout_features,
                    train_targets, device, args.batch_size)

    meta = {
        "model": "hybrid", "perception": "v2",
        "detections": args.detections, "det_dir": str(det_dir),
        "feature_spec": spec.to_dict(),
        "gate": args.gate, "gate_tau": args.tau,
        "gate_col_names": [spec.columns[i] for i in gate_cols],
        "sections": args.sections,
        "train_episodes": [p.name for p in train_eps],
        "holdout_episodes": [p.name for p in holdout_eps],
        "n_train_chunks": len(train_samples),
        "n_holdout_chunks": len(holdout_samples),
        "add_weight": args.add_weight, "cap_course": args.cap_course,
        "horizon": args.horizon, "stride": args.stride,
        "target_shift": args.target_shift, "epochs": args.epochs,
        "lr": args.lr, "weight_decay": args.weight_decay,
        "batch_size": args.batch_size, "loss": args.loss, "seed": args.seed,
        "stage": args.stage, "require_in_race": require_in_race,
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
                      ("perception", "detections", "gate", "gate_col_names",
                       "gate_alpha", "n_train_chunks")}, indent=2))


if __name__ == "__main__":
    main()
