# Vakthros failure map — statistics

Every number here is emitted by the renderer that draws the figure
(`docs/deprecated/defense/mkr2/figures/vakthros_map_clean.png`), so the document and the picture
cannot drift apart. Regenerate both together.

## Sample

- **33 policy flights** on Vakthros Ascent, **21 distinct models**,
  spanning five generations (v1 `policy_*`, v2, g2, g3, g5) and four architectures.
- **330 takeover onsets**, **341 takeover runs**, **598 policy-flying runs**.
- Human reference: 2 clean-optimal runs (g5_vak_opt1, g5_vak_opt2), 6076 positions.
- Course extent: 1621 yd north-south x 1163 yd east-west.

## Clustering

Gaussian mean-shift, bandwidth **55 yd**, modes merged within bw/4, clusters with >=5 onsets shown.
Mean-shift replaced single-link on 2026-08-28: single-link chained along the
route, producing one 150-onset 'cluster' centred in open air inside the loop.
Bandwidth is a resolution knob, not a fit - 40 yd gives 15 clusters, 55 gives
13, 70 gives 12, 120 gives 6, and the shared-ness conclusion holds at all of them.

**13 clusters.** `r68` = radius containing 68% of the cluster's onsets.

| # | onsets | models | r68 (yd) | centre x (N) | centre y (W) |
|---|---|---|---|---|---|
| 0 | 48 | 19 | 96 | -2097 | -2693 |
| 1 | 47 | 20 | 93 | -2726 | -2661 |
| 2 | 36 | 18 | 105 | -3125 | -3580 |
| 3 | 35 | 16 | 96 | -1792 | -2742 |
| 4 | 28 | 13 | 64 | -1772 | -2986 |
| 5 | 25 | 14 | 69 | -3039 | -3384 |
| 6 | 25 | 16 | 87 | -3122 | -3049 |
| 7 | 22 | 12 | 87 | -1948 | -3158 |
| 8 | 18 | 12 | 50 | -2350 | -2673 |
| 9 | 15 | 8 | 43 | -2166 | -3399 |
| 10 | 11 | 7 | 40 | -2980 | -2822 |
| 11 | 8 | 5 | 54 | -2294 | -3571 |
| 12 | 7 | 5 | 44 | -2498 | -3709 |

**Single-model clusters: 0.** Minimum models per cluster 5, median 13, of 21.
A cluster hit by many models is a property of the COURSE; one hit by a single
model is a property of that model. Only the second is fixable by training.

## Onsets per flight, by model

| model | flights | onsets/flight |
|---|---|---|
| `policy_fac_no_next` | 1 | 18.0 |
| `policy_hybrid_dag_mix` | 1 | 16.0 |
| `policy_fac_base` | 1 | 16.0 |
| `policy_fac_gateany` | 1 | 15.0 |
| `g2_pass_tau10_a00` | 1 | 14.0 |
| `v2_pass_slide_a00_none` | 1 | 13.0 |
| `g2_a005_tau05` | 1 | 13.0 |
| `policy_r40_facing` | 4 | 11.8 |
| `policy_r40_facing_vec512` | 2 | 11.5 |
| `g2_a005_tau10` | 1 | 11.0 |
| `g2_pass_slide` | 1 | 11.0 |
| `v2_min_slide_none` | 2 | 10.0 |
| `v2_pass_slide_a00_mid` | 1 | 9.0 |
| `policy_hybrid_r60` | 1 | 9.0 |
| `g3_pass_split` | 1 | 9.0 |
| `policy_hybrid_r40` | 1 | 8.0 |
| `policy_fac_gateany_a01` | 2 | 7.5 |
| `g5_gen3clean` | 2 | 7.5 |
| `v2_min_slide_mid` | 1 | 7.0 |
| `v2_pass_slide_mid` | 2 | 7.0 |
| `g5_bigdata` | 5 | 5.4 |

**This column is protocol-confounded and must not be read as a model ranking.**
`docs/EVAL_PROTOCOL.md:23` (frozen 2026-08-24) instructs "Arm, then do not touch
the mouse." Flights before and after that instruction are not comparable: median
takeover%% is 48.0 for free-intervention runs against 12.8 under the protocol, a
3.8x shift caused by operator instructions alone. Co-location across models is
immune to this; the rate is not.

## Compaction and what the lines mean

- **8 flights uncompacted** - the gray line is the whole flight.
- **25 flights compacted** - only takeover runs +/- pad survive in
  `ticks.jsonl`, so gray is truncated. 86871 policy ticks in those flights,
  22872 still carry a position: **position destroyed for 63999 ticks (73.7%)**.
- **Red is complete in every flight** - compaction preserves takeover runs, so
  all 330 onsets and 341 runs are real and whole.
- **Gray understates unaided flight; it never overstates it.**
- Polylines break at a `seq` gap > 30. Uncompacted flights have NO
  gap above 30 at all; the largest compacted hole is 6168. Without the break the
  renderer draws straight lines across country never flown. 236 such holes exist
  in the tick streams; the renderer bridges 240, the difference being that it
  walks the policy-matched sequence rather than the raw tick stream.
- Per-flight position loss across the 25 compacted flights ranges 22.7% to 90.6%
  (median 73.5%) - the aggregate 73.7% hides a very wide spread.
- The position is **not recoverable**. `policy_full.jsonl` survives compaction
  intact but carries no position (all 19 keys are policy-side). Telemetry travels
  inside the frame pixels and `frames.bin` was compacted in lockstep.
  `ticks.jsonl.bak` is not a pre-compaction backup - same row count as the live file.

## Coordinates and the map transform

`telem.x`/`telem.y` come from WoW's `UnitPosition('player')` - continent-space
yards, **not** the 0-100 in-game map coordinates. The world frame is rotated
relative to a map image: **+x = north, +y = west**, so on a north-up map the
horizontal axis is **-y** and the vertical axis is **+x**.
`z` is never recorded (always 0 in the open world, PROJECT.md 3.1), so all
clustering is ground-plane: Vakthros is an ascent, and two failures at the same
x/y but different altitudes merge into one point.

- Anchor: race start, world (-2257.4, -2721.9) = in-game
  map 71.3, 24.7. Measured across the 8 showcase
  flights, sd 3.0 / 1.1 yd.
- Scale: **7.0 yd/px, PROVISIONAL** - fitted by eye against the Azure Span
  map, not derived. One anchor fixes position only; a second in-game coordinate
  offset in both axes would pin scale and confirm the pixels are square in world terms.
- Crop: 200 yd horizontal / 100 yd vertical margin around the
  route+onset bounding box.

## Files

| file | contents |
|---|---|
| `vakthros_map_clean.png` | the map alone, no decoration, axes fill the figure |
| `vakthros_map_colorbar.png` | detachable colour scale, transparent |
| `vakthros_map_legend.png` | detachable line legend, transparent |
| `vakthros_map_all.png` | same figure with legend and heading attached |
