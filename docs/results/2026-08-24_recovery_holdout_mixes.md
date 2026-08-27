# Recovery-holdout mix results — 2026-08-24 23:23

Holdout: `dag_vakthros` + `dag_river_rapids` (553 chunks), two courses
that appear nowhere in training. First holdout in this project containing
GENUINE ring-loss (up to 2.0s) rather than detector flicker — run22 tops
out at 0.21s and was retired as holdout, returning its 1068 chunks to
training.

| model | takeover share | rmse | amp_yaw | amp_pitch |
|---|---|---|---|---|
| `policy_hybrid_r60` | 59.4% | 1.660 | 0.49 | 0.31 |
| `policy_hybrid_r40` | 39.4% | 1.660 | 0.43 | 0.29 |
| `policy_hybrid_rall` | 21.0% | 1.666 | 0.37 | 0.23 |

Composition: wild_preserve_stalom capped at 20.0% of the takeover pool
(548 of 2287 kept, 1739 unused) for r60/r40; rall uses everything uncapped.

- **RMSE is flat** (1.660 / 1.660 / 1.666). Recovery share does not change
  per-tick error on unseen courses — expected, since on high-variance
  recovery frames the error-minimising output is near-zero, so committing
  harder costs exactly what it gains.
- **Amplitude scales monotonically** with takeover share, on real losses
  rather than flicker.
- **NOT comparable to any earlier number**: different holdout, harder and
  higher-variance target (rmse ~1.66 here vs ~0.8 on run22).

## Still to do

The scale-invariant check — correlation and commitment/sustain on the
no-detection slice — has NOT been run on these three. Amplitude alone
cannot distinguish "commits correctly" from "louder noise"; that is the
measurement that decides whether recovery training works, and this is the
first holdout where it can be asked honestly.

## Raw log

```
=============== [23:08:09] START policy_hybrid_r60
cap-course wild_preserve_stalom <= 20%: kept 548 of 2287 (1739 unused) -> takeover pool 2741, wild_preserve_stalom = 20.0%
add-weight 9.0: 2741 recovery chunks -> 24669 (16833 base) = 41502 total
total: 41502 train / 553 holdout chunks
holdout at epoch 10:
policy            1.669    1.848    1.468    12.849     10.316     0.46     0.28
policy            1.660    1.834    1.465    12.689     10.280     0.49     0.31
### policy_hybrid_r60 wall 405.01 s
### [23:14:54] DONE policy_hybrid_r60 exit=0
=============== [23:14:54] START policy_hybrid_r40
cap-course wild_preserve_stalom <= 20%: kept 548 of 2287 (1739 unused) -> takeover pool 2741, wild_preserve_stalom = 20.0%
add-weight 4.0: 2741 recovery chunks -> 10964 (16833 base) = 27797 total
total: 27797 train / 553 holdout chunks
holdout at epoch 10:
policy            1.681    1.877    1.459    13.190     10.241     0.41     0.29
policy            1.660    1.840    1.457    12.868     10.208     0.43     0.29
### policy_hybrid_r40 wall 278.28 s
### [23:19:33] DONE policy_hybrid_r40 exit=0
=============== [23:19:33] START policy_hybrid_rall
total: 21313 train / 553 holdout chunks
holdout at epoch 10:
policy            1.664    1.846    1.459    12.931     10.233     0.34     0.21
policy            1.666    1.854    1.453    13.026     10.184     0.37     0.23
### policy_hybrid_rall wall 224.42 s
### [23:23:17] DONE policy_hybrid_rall exit=0
=============== [23:23:17] REVISED MIX BATCH COMPLETE
```
