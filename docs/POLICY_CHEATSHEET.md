# Policy cheatsheet

Copy a name straight into the live UI's **policy** field - name only, no path.
Generated 2026-08-24.

## Mainline — `hybrid_dag` family

Trained from `policy_hybrid_gated` plus 2285 recovery chunks from ten takeover
recordings, at increasing weight. **Fly at ensemble decay 1.0.**

| name | recovery % | rmse | amp_yaw | **no-det amp** | notes |
|---|---|---|---|---|---|
| `policy_hybrid_dag_mix` | 12.7% | 0.774 | 0.60 | 0.37 | near-neutral yaw bias; best direction score live |
| `policy_hybrid_dag_w3` | 30.3% | 0.799 | 0.70 | 0.50 | |
| `policy_hybrid_dag_w6` | 46.5% | 0.870 | 0.84 | **0.66** | snappiest blind turns; carries a **+12 deg/s right bias** |
| `policy_hybrid_dag_only` | 100% | 0.951 | 0.93 | 1.13 | diagnostic only - has forgotten how to race |

Kept alongside as references, not candidates:

| name | why it is still here |
|---|---|
| `policy_hybrid_gated` | the pre-DAgger baseline every dag_* number is measured against |
| `policy_vector_v2` | detection-only reference; still the best close-range flyer |

Everything else is in `archive_superseded/` (14) and `archive_pre_trim/` (6),
each with a README saying why.

## Reading the columns

- **no-det amp** is the one that matters now: predicted yaw std / human yaw std
  on frames with **no current detection**. The baseline manages 0.31 - it goes
  *more* timid exactly when it needs to act. That number is "drifts straight".
- Amplitude is **sign-agnostic**, which is why it is the right metric when the
  ring is behind you and either turn is valid. Correlation and RMSE penalise a
  correct-but-mirrored choice; amplitude does not.
- **rmse rising with recovery weight is expected**, not a regression: the
  hedging predictor is the RMSE-optimal one, so escaping mean-collapse must
  cost RMSE.

## Known open issue

The recovery chunks carry a rightward *magnitude* skew (mean +0.698 vs the base
set's +0.042). Weighting amplifies it, which is why `w6` shows +12 deg/s of
right bias and turns toward the last-known ring only 27% of the time, against
`dag_mix`'s 47%. **Balance recovery direction when collecting more data.**

## Live UI settings that are not the model

    chunked execution   [x]
    temporal ensemble   [x]
    ensemble decay      1.0   (0.3 = more aggression, less routing decisiveness)
    latency-compensate  [ ]
    plan tick s         0.021
