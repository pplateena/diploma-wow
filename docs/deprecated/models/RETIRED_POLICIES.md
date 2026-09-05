# Retired policy checkpoints — 2026-09-05

Every chunked action policy the project trained, except the three kept as live
baselines. **The checkpoints themselves are gone**; this file is what remains.

Kept: `g3_pass_split`, `g5_bigdata`, `g5_gen3clean` — 43.3 MB each, in
`data/models/hybrid/policies/`. Weights are all a live comparison needs, and
keeping them decouples "can still compare" from "still carrying the training
data behind it".

## A convention this deletion broke, deliberately

`data/models/hybrid/README.md` states the project's own rule:

> Moving a checkpoint into a `retired_*/` subdirectory removes it from every
> dropdown and every default while leaving it loadable by explicit path — that
> is exactly what retirement means here, **and why it is a move and never a
> delete**.

The 13 subdirectories below were that mechanism working as designed. They were
deleted anyway on the owner's instruction, as part of the 2026-09-05 retirement
that also removed 138 episodes (1,135 GB). The trade: ~3.8 GB of lineage for a
tree that only holds what the next generation stands on.

**So a checkpoint named here cannot be reloaded.** Only its description
survives. Anything below that reads as a live pointer is history.

## What was removed

| location | checkpoints | size |
|---|---:|---:|
| `archive_e136_cache/` | 3 | 44 MB |
| `archive_pre_trim/` | 6 | 174 MB |
| `archive_superseded/` | 14 | 348 MB |
| `retired_ctl_lean/` | 5 | 174 MB |
| `retired_dag_weighting/` | 4 | 173 MB |
| `retired_gen2_gate_arms/` | 3 | 130 MB |
| `retired_glide_rate_raw/` | 2 | 87 MB |
| `retired_recovery_mix/` | 2 | 87 MB |
| `retired_v1_generation/` | 23 | 996 MB |
| `retired_v2_prefold/` | 14 | 606 MB |
| `retired_vec_embed/` | 5 | 218 MB |
| `session_2026-08-25/` | 8 | 347 MB |
| `stash_passthrough/` | 4 | 173 MB |
| *(top level, unkept)* | 14 | 606 MB |
| **total** | **107** | **4.06 GB** |

## The registry, as it stood

Derived by `scripts/model_registry.py --archived --md` immediately before
deletion — read from each checkpoint's own `meta`, not hand-maintained, so it
could not drift from the artefacts it describes.

`flights` is how many recorded episodes were flown with that checkpoint;
`chunks` is train/holdout chunk counts; `knob` is reconstructed from the
checkpoint's architecture and feature config rather than its filename, because
a model named for one thing and trained as another has happened here.

| model | dim | gen | knob | trained | flights | chunks | dir |
|---|---|---|---|---|---|---|---|
| policy_hybrid_dag_mix | 21 | v1 | gate-cur | 2026-08-24 19:43 | 7 | 18050/1068 | retired_dag_weighting |
| g2_a005_tau05 | 16 | v2 | 16col gate-sliding tau=0.05 alpha=0.05 h=8 | 2026-08-26 17:08 | 0 | 51880/4044 | retired_gen2_gate_arms |
| g2_a005_tau10 | 16 | v2 | 16col gate-sliding tau=0.1 alpha=0.05 h=8 | 2026-08-26 17:04 | 0 | 51880/4044 |  |
| g2_a005t10_glide | 17 | v2 | 17col gate-sliding tau=0.1 alpha=0.05 h=8 @glide_rate | 2026-08-26 19:39 | 0 | 51880/4044 | retired_glide_rate_raw |
| g2_a005t10_glide2 | 17 | v2 | 17col gate-sliding tau=0.1 alpha=0.05 h=8 @glide_rate | 2026-08-26 20:40 | 0 | 51880/4044 |  |
| g2_pass_glide | 17 | v2 | 17col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_rate | 2026-08-26 19:35 | 0 | 51880/4044 | retired_glide_rate_raw |
| g2_pass_glide2 | 17 | v2 | 17col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_rate | 2026-08-26 20:35 | 0 | 51880/4044 |  |
| g2_pass_h2 | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.1 h=2 | 2026-08-26 19:27 | 0 | 54527/4272 | retired_gen2_gate_arms |
| g2_pass_h4 | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.1 h=4 | 2026-08-26 19:23 | 0 | 53638/4196 |  |
| g2_pass_slide | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.1 h=8 | 2026-08-26 16:06 | 0 | 51880/4044 |  |
| g2_pass_tau10_a00 | 16 | v2 | 16col gate-sliding tau=0.1 alpha=0.0 h=8 | 2026-08-26 16:42 | 0 | 51880/4044 | retired_gen2_gate_arms |
| g3_a005_split | 18 | v2 | 18col gate-sliding tau=0.1 alpha=0.05 h=8 @glide_decel @boost | 2026-08-26 22:26 | 0 | 51880/4044 |  |
| g3_nopass_split | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.0 h=8 @glide_decel @boost | 2026-08-26 22:21 | 0 | 51880/4044 |  |
| g3_pass_split | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_decel @boost | 2026-08-26 22:16 | 0 | 51880/4044 |  |
| g3_pass_split_h4 | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=4 @glide_decel @boost | 2026-08-26 22:47 | 0 | 53638/4196 |  |
| g4_a010_t10 | 18 | v2 | 18col gate-sliding tau=0.1 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 01:16 | 0 | 51880/4044 |  |
| g5_a005 | 18 | v2 | 18col gate-sliding tau=0.1 alpha=0.05 h=8 @glide_decel @boost | 2026-08-27 03:37 | 0 | 11023/1430 |  |
| g5_a010t10 | 18 | v2 | 18col gate-sliding tau=0.1 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 03:37 | 0 | 11023/1430 |  |
| g5_bigdata | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 13:01 | 0 | 45149/1430 |  |
| g5_gen3clean | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 13:03 | 0 | 30583/3367 |  |
| g5_optonly | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 04:00 | 0 | 5627/1430 |  |
| g5_pass | 18 | v2 | 18col gate-sliding tau=0.3 alpha=0.1 h=8 @glide_decel @boost | 2026-08-27 03:35 | 0 | 11023/1430 |  |
| policy_fac_base | 23 | v1 | gate-cur facing | 2026-08-25 12:59 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_consensus | 25 | v1 | gate-cur facing | 2026-08-25 20:23 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_gateany | 23 | v1 | gate-any facing | 2026-08-25 15:39 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_gateany_a01 | 23 | v1 | gate-any alpha=0.1 facing | 2026-08-25 15:52 | 0 | 35481/846 |  |
| policy_fac_gateany_consensus | 25 | v1 | gate-any facing | 2026-08-25 20:30 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_gateany_half | 23 | v1 | gate-any facing scale_cols x0.5 | 2026-08-25 15:53 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_geom_only | 23 | v1 | gate-cur facing drop[4]:cur.fresh,nxt.fresh,nxt.age... | 2026-08-25 13:34 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_age | 23 | v1 | gate-cur facing drop[2]:cur.age,nxt.age | 2026-08-25 13:27 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_conf | 23 | v1 | gate-cur facing drop[2]:cur.conf,nxt.conf | 2026-08-25 13:03 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_curfresh | 23 | v1 | gate-cur facing drop[1]:cur.fresh | 2026-08-25 13:15 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_curfresh_next | 23 | v1 | gate-cur facing drop[9]:cur.fresh,nxt.u,nxt.v... | 2026-08-25 13:28 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_next | 23 | v1 | gate-cur facing drop[8]:nxt.u,nxt.v,nxt.fresh... | 2026-08-25 13:01 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_next_meta | 23 | v1 | gate-cur facing drop[4]:nxt.fresh,nxt.age,nxt.conf... | 2026-08-25 13:17 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_no_uvrate | 23 | v1 | gate-cur facing drop[6]:cur.du,cur.dv,cur.rate_p... | 2026-08-25 13:18 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_nxt_half | 23 | v1 | gate-cur facing scale_cols x0.5 | 2026-08-25 15:41 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_nxt_quarter | 23 | v1 | gate-cur facing scale_cols x0.25 | 2026-08-25 15:53 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_nxt_xyconf | 23 | v1 | gate-cur facing drop[5]:nxt.fresh,nxt.age,nxt.du... | 2026-08-25 15:42 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_scale | 31 | v1 | gate-cur facing scale/tau | 2026-08-25 13:04 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_scale_cur | 31 | v1 | gate-cur facing scale/tau drop[4]:nxt.scale,nxt.scale_rate,nxt.tau... | 2026-08-25 13:19 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_tau_only | 31 | v1 | gate-cur facing scale/tau drop[4]:cur.scale,cur.scale_rate,nxt.scale... | 2026-08-25 13:29 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_uv_facing | 23 | v1 | gate-cur facing drop[19]:cur.fresh,cur.age,cur.conf... | 2026-08-25 14:15 | 0 | 35481/846 | retired_v1_generation |
| policy_fac_uv_only | 23 | v1 | gate-cur facing drop[21]:cur.fresh,cur.age,cur.conf... | 2026-08-25 14:08 | 0 | 35481/846 | retired_v1_generation |
| policy_frame_curve | - | ? | baseline | 2026-08-24 13:38 | 0 | 6552/1068 | archive_pre_trim |
| policy_frame_pixels | - | ? | baseline | 2026-08-24 01:27 | 0 | 6552/1068 | archive_pre_trim |
| policy_frame_v2 | - | ? | baseline | 2026-08-24 15:22 | 0 | 15765/1068 | archive_superseded |
| policy_hybrid_dag_only | 21 | v1 | gate-cur | 2026-08-24 19:54 | 0 | 2285/1068 | retired_dag_weighting |
| policy_hybrid_dag_w3 | 21 | v1 | gate-cur | 2026-08-24 19:47 | 0 | 22620/1068 | retired_dag_weighting |
| policy_hybrid_dag_w6 | 21 | v1 | gate-cur | 2026-08-24 19:52 | 0 | 29475/1068 | retired_dag_weighting |
| policy_hybrid_full_v2 | 21 | v1 | baseline | 2026-08-24 14:59 | 0 | 15765/1068 | archive_superseded |
| policy_hybrid_gated | 21 | v1 | gate-cur | 2026-08-24 15:17 | 0 | 15765/1068 | retired_ctl_lean |
| policy_hybrid_gated64 | 21 | v1 | gate-cur img_embed=64 | 2026-08-24 15:17 | 0 | 15765/1068 | archive_superseded |
| policy_hybrid_gated_ts2 | 21 | v1 | gate-cur | 2026-08-24 15:58 | 0 | 15761/1067 | archive_superseded |
| policy_hybrid_gated_ts3 | 21 | v1 | gate-cur | 2026-08-24 16:01 | 0 | 15758/1067 | archive_superseded |
| policy_hybrid_gated_ts4 | 21 | v1 | gate-cur | 2026-08-24 16:04 | 0 | 15754/1066 | archive_superseded |
| policy_hybrid_h8_perclass | 45 | v1 | baseline | 2026-08-23 19:35 | 0 | 13104/2137 | archive_e136_cache |
| policy_hybrid_img64_v2 | 21 | v1 | img_embed=64 | 2026-08-24 15:09 | 0 | 15765/1068 | archive_superseded |
| policy_hybrid_perclass | 15 | v1 | baseline | 2026-08-24 01:32 | 0 | 6552/1068 | archive_superseded |
| policy_hybrid_perclass_frozen | 21 | v1 | baseline | 2026-08-24 12:18 | 0 | 6552/1068 | archive_pre_trim |
| policy_hybrid_perclass_uvrate | 21 | v1 | baseline | 2026-08-24 11:40 | 0 | 6552/1068 | archive_pre_trim |
| policy_hybrid_r40 | 21 | v1 | gate-cur | 2026-08-24 23:19 | 0 | 27797/553 | retired_v1_generation |
| policy_hybrid_r40_ctl | 21 | v1 | gate-cur | 2026-08-25 01:29 | 0 | 27797/553 | retired_ctl_lean |
| policy_hybrid_r40_ctl | 21 | v1 | gate-cur | 2026-08-25 01:29 | 0 | 27797/553 | session_2026-08-25 |
| policy_hybrid_r40_lean | 19 | v1 | gate-cur lean | 2026-08-25 01:24 | 0 | 27797/553 | retired_ctl_lean |
| policy_hybrid_r40_lean | 19 | v1 | gate-cur lean | 2026-08-25 01:24 | 0 | 27797/553 | session_2026-08-25 |
| policy_hybrid_r60 | 21 | v1 | gate-cur | 2026-08-24 23:14 | 0 | 41502/553 | retired_recovery_mix |
| policy_hybrid_rall | 21 | v1 | gate-cur | 2026-08-24 23:23 | 0 | 21313/553 | retired_recovery_mix |
| policy_r40_a01 | 21 | v1 | gate-cur alpha=0.1 | 2026-08-25 11:19 | 0 | 27797/553 | stash_passthrough |
| policy_r40_a02 | 21 | v1 | gate-cur alpha=0.2 | 2026-08-25 11:24 | 0 | 27797/553 | stash_passthrough |
| policy_r40_a03 | 21 | v1 | gate-cur alpha=0.3 | 2026-08-25 01:55 | 0 | 27797/553 | session_2026-08-25 |
| policy_r40_a03 | 21 | v1 | gate-cur alpha=0.3 | 2026-08-25 01:55 | 0 | 27797/553 | stash_passthrough |
| policy_r40_a07 | 21 | v1 | gate-cur alpha=0.7 | 2026-08-25 02:04 | 0 | 27797/553 | session_2026-08-25 |
| policy_r40_a07 | 21 | v1 | gate-cur alpha=0.7 | 2026-08-25 02:04 | 0 | 27797/553 | stash_passthrough |
| policy_r40_ctl2 | 21 | v1 | gate-cur | 2026-08-25 02:04 | 0 | 27797/553 | retired_ctl_lean |
| policy_r40_ctl2 | 21 | v1 | gate-cur | 2026-08-25 02:04 | 0 | 27797/553 | session_2026-08-25 |
| policy_r40_facing | 23 | v1 | gate-cur facing | 2026-08-25 01:55 | 0 | 27797/553 | retired_v1_generation |
| policy_r40_facing | 23 | v1 | gate-cur facing | 2026-08-25 01:55 | 0 | 27797/553 | session_2026-08-25 |
| policy_r40_facing_vec256 | 23 | v1 | gate-cur vec_embed=256 facing | 2026-08-25 10:56 | 0 | 27797/553 | retired_vec_embed |
| policy_r40_facing_vec512 | 23 | v1 | gate-cur vec_embed=512 facing | 2026-08-25 10:51 | 0 | 27797/553 | retired_vec_embed |
| policy_r40_facing_vec512_lean | 21 | v1 | gate-cur vec_embed=512 facing lean | 2026-08-25 11:01 | 0 | 27797/553 | retired_vec_embed |
| policy_r40_vec256 | 21 | v1 | gate-cur vec_embed=256 | 2026-08-25 01:55 | 0 | 27797/553 | retired_vec_embed |
| policy_r40_vec256 | 21 | v1 | gate-cur vec_embed=256 | 2026-08-25 01:55 | 0 | 27797/553 | session_2026-08-25 |
| policy_r40_vec512 | 21 | v1 | gate-cur vec_embed=512 | 2026-08-25 02:04 | 0 | 27797/553 | retired_vec_embed |
| policy_r40_vec512 | 21 | v1 | gate-cur vec_embed=512 | 2026-08-25 02:04 | 0 | 27797/553 | session_2026-08-25 |
| policy_vector_h8_perclass | 45 | v1 | baseline | 2026-08-23 19:12 | 0 | 13104/2137 | archive_e136_cache |
| policy_vector_h8_pooled | 25 | v1 | baseline | 2026-08-23 19:12 | 0 | 13104/2137 | archive_e136_cache |
| policy_vector_perclass | 21 | v1 | baseline | 2026-08-24 01:51 | 0 | 6552/1068 | archive_superseded |
| policy_vector_perclass_sticky25 | 21 | v1 | baseline | 2026-08-24 11:31 | 0 | 6552/1068 | archive_pre_trim |
| policy_vector_perclass_sticky50 | 21 | v1 | baseline | 2026-08-24 11:32 | 0 | 6552/1068 | archive_pre_trim |
| policy_vector_ts1 | 21 | v1 | baseline | 2026-08-24 16:52 | 0 | 15765/1068 | archive_superseded |
| policy_vector_ts2 | 21 | v1 | baseline | 2026-08-24 16:52 | 0 | 15761/1067 | archive_superseded |
| policy_vector_ts3 | 21 | v1 | baseline | 2026-08-24 16:52 | 0 | 15758/1067 | archive_superseded |
| policy_vector_ts4 | 21 | v1 | baseline | 2026-08-24 16:53 | 0 | 15754/1066 | archive_superseded |
| policy_vector_ts6 | 21 | v1 | baseline | 2026-08-24 16:53 | 0 | 15747/1065 | archive_superseded |
| policy_vector_v2 | 21 | v1 | baseline | 2026-08-24 16:53 | 0 | 15765/1068 | retired_ctl_lean |
| v2_like1_any_mid | 17 | v2 | 17col gate-any tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 01:45 | 0 | 35481/846 | retired_v2_prefold |
| v2_like1_any_none | 17 | v2 | 17col gate-any tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 01:48 | 0 | 35481/846 | retired_v2_prefold |
| v2_like1_slide_mid | 17 | v2 | 17col gate-sliding tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 01:51 | 0 | 35481/846 | retired_v2_prefold |
| v2_like1_slide_none | 17 | v2 | 17col gate-sliding tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 01:54 | 0 | 35481/846 | retired_v2_prefold |
| v2_min_any_mid | 13 | v2 | 13col gate-any tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 01:58 | 0 | 35481/846 | retired_v2_prefold |
| v2_min_any_none | 13 | v2 | 13col gate-any tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 02:01 | 0 | 35481/846 | retired_v2_prefold |
| v2_min_slide_mid | 13 | v2 | 13col gate-sliding tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 02:03 | 0 | 35481/846 | retired_v2_prefold |
| v2_min_slide_none | 13 | v2 | 13col gate-sliding tau=0.3 alpha=0.1 h=8 no-passage | 2026-08-26 02:04 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_any_mid | 16 | v2 | 16col gate-any tau=0.3 alpha=0.1 h=8 | 2026-08-26 01:47 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_any_none | 16 | v2 | 16col gate-any tau=0.3 alpha=0.1 h=8 | 2026-08-26 01:49 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_slide_a00_mid | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.0 h=8 | 2026-08-26 02:00 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_slide_a00_none | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.0 h=8 | 2026-08-26 02:01 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_slide_mid | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.1 h=8 | 2026-08-26 01:53 | 0 | 35481/846 | retired_v2_prefold |
| v2_pass_slide_none | 16 | v2 | 16col gate-sliding tau=0.3 alpha=0.1 h=8 | 2026-08-26 01:55 | 0 | 35481/846 | retired_v2_prefold |

---

# Appendix — the retired-directory READMEs

Each `retired_*/` and `archive_*/` directory carried its own README recording
what the group was, what it measured, and how often it was flown. Those files
were deleted with the checkpoints. They are reproduced verbatim below, because
they are the only account of *why* each group existed and what it established.


## `archive_e136_cache/`

# Archived policies — trained on the `yolo_2class_e136` detector cache

`policy_vector_h8_pooled`, `policy_vector_h8_perclass`, `policy_hybrid_h8_perclass`.

Archived 2026-08-24, not renamed. Renaming them into the new
`policy_<family>_<design>` scheme would imply they are comparable to the
policies trained after it, and they are not: they were trained on the
detection cache produced by `yolo_2class_e136`, before `yolo_2class` was
replaced by the promoted `yolo_2class_e40_weighted` and before the frame
coherence pass existed. Their inputs came from a different detector.

Reproduce them against `data/policy_cache/hybrid_e136/` (`--cache-dir`),
which is the matching archived cache. Each checkpoint's own `meta` carries
its full `feature_config`, episode split, stage and git sha.

Invisible to `mountnav.stages.default_model`, which globs `policy_*.pt`
non-recursively in the parent directory.


## `archive_pre_trim/`

# archive_pre_trim — superseded 2026-08-24

Everything here was trained on the **pre-trim, 4-episode** dataset
(run21/23/24/25, holdout run22, ~6552 chunks). On 2026-08-24 the episodes were
trimmed of 3-10% noise frames and six more clean laps were added (run26-31),
giving 10 training episodes / ~15765 chunks.

**These checkpoints are not comparable to anything trained after that**: the
normalization stats, the section mix, and the frames themselves all changed.
They are kept because docs/devlog.md quotes their numbers, and because the
live verdicts recorded there refer to these exact files.

Still in the live directory (deliberately):

- `policy_vector_perclass.pt`   - the model that flew best pre-trim, the
                                  reference every live review is against
- `policy_hybrid_perclass.pt`   - the "stagnant, yaw almost missing" hybrid
                                  (amp_yaw 0.22); the worked example for why
                                  RMSE is a poor proxy for controllability


## `archive_superseded/`

# archive_superseded — retired 2026-08-24

Directions that were tested and closed out. Kept because docs/devlog.md quotes
their numbers; none is a candidate.

| checkpoint(s) | why retired |
|---|---|
| `policy_hybrid_gated64`, `policy_hybrid_img64_v2` | image bottleneck. Gated-512 beat gated-64 (0.772 vs 0.779); the bottleneck bought nothing and slightly hurt |
| `policy_hybrid_full_v2` | ungated hybrid. Degrades ring tracking (92.6% -> 75.5% toward-ring as pixel influence rises) and its RMSE advantage on no-detection frames was a hedging artifact |
| `policy_frame_v2` | pixels-only control. Best 0.820, never beat detection-only, pitch amplitude stuck at 0.22-0.28 |
| `policy_hybrid_gated_ts2/3/4`, `policy_vector_ts1..ts6` | target-shift sweep. Amplitude falls monotonically with shift and RMSE is not comparable across shifts by construction. No live benefit found |
| `policy_hybrid_perclass`, `policy_vector_perclass` | pre-trim (4-episode) references. Not comparable to anything trained after the trim |

Also see `archive_pre_trim/` for the earlier generation.


## `retired_ctl_lean/`

*(no README)*


## `retired_dag_weighting/`

*(no README)*


## `retired_gen2_gate_arms/`

# Retired: the gen2 arms that lost — 2026-08-26

Three gen2 checkpoints, 130 MB, 3 flights between them. Each is one arm of a
sweep whose winner is still in `policies/`; each has an explicit negative
verdict in `docs/devlog.md`, not just a worse number.

| checkpoint | knob | flights | episodes |
|---|---|---|---|
| `g2_a005_tau05` | gate tau **0.05**, alpha 0.05 | 2 | `g2_a005t05_vakthros` (13.0%), `g2_a005t05_wild` (7.0%) |
| `g2_pass_tau10_a00` | gate tau 0.10, alpha **0.00** | 1 | `g2_tau10_vakthros` (15.5%) |
| `g2_pass_h2` | **horizon 2** | 0 | never flown |

All three share the surviving generation's spec, detection set
(`density_lb050_p098_pk050_cur020_nex040`) and training set — only the named
knob differs, so each retirement is a clean single-variable comparison
against a sibling still in `policies/`.

## `g2_a005_tau05` — tau below ~0.10 over-reacts to flickers

The four-way gate matrix on vakthros (devlog 2026-08-26 18:00):

    episode                 a     tau   tko%  yawrev  |yaw|  commit  loss
    g2_pass_vakthros      0.10   0.30   12.0   0.74   22.39   30.2   1/0
    g2_tau10_vakthros     0.00   0.10   15.5   0.87   25.24   29.1   5/1
    g2_a005t10_vakthros   0.05   0.10   12.6   0.93   23.40   25.2   0/0
    g2_a005t05_vakthros   0.05   0.05   13.0   1.16   26.87   23.1   2/0

**Highest yaw-reversal rate of the four (1.16) and 2 losses**, exactly as the
mechanism predicted: 56-63% of detection gaps are 1-3 frames, and tau=0.05
reaches 87% pixels by 0.1 s, so it hands the image branch control during
flickers that do not warrant it. That is what the gate exists to avoid.
The user's read of `g2_a005t05_wild`: *"bit undecisive on 2 rings, lost
trajectory mid bad... sometimes recoveries performed opposite the optimal
way"*.

Superseded by `g2_a005_tau10` (kept — 0 flight losses, *"one of the best
flights yet"*).

## `g2_pass_tau10_a00` — the alpha=0 arm, and the passthrough question is now settled

Worst of the gen2 gate matrix: 15.5% takeover and **5 flight losses**, the
most of any gen2 flight. It also refuted the reasoning it was built to test —
predicted MORE course-memory pull than `g2_pass_slide`, measured +1.1% shift
against -9.2% (devlog 2026-08-26 17:00). The constant alpha floor, not the
ramp, is what drags steering toward course memory.

The passthrough question it was one datapoint in has since been answered
cleanly, on identical 18-column vectors with only alpha differing (devlog
2026-08-26 22:45):

    g3_pass_split    alpha 0.10    5.5% takeover, 0 losses, 87.0s
    g3_nopass_split  alpha 0.00   14.9% takeover, 1 loss,  97.9s

**2.7x on takeover.** Both of those are kept; this one is a confounded
earlier attempt at the same measurement.

## `g2_pass_h2` — never flown

Horizon-2 arm of the horizon sweep (h2 / h4 / h8), trained 2026-08-26 19:27.
Never flown and never written up — the sweep produced one flight, of
`g2_pass_h4`. **`g2_pass_h4` is deliberately kept**: the horizon axis is live
research (`g3_pass_split_h4` trained 2026-08-26 22:42, the split-column
re-test of exactly this question), and h4's review is the only live evidence
the axis has.

## Hard to reproduce?

No. Each carries `feature_spec`, `train_episodes`, `holdout_episodes`,
normalization, seed and `git_sha` (`ecdfaa2a`), against an intact,
md5-checked detection set. Move a `.pt` back into `policies/` to fly it.


## `retired_glide_rate_raw/`

# Retired: the raw `@glide_rate` column — 2026-08-26

Two gen2 checkpoints, 87 MB, 3 flights between them. Both carry a
**17-column vector whose 17th column is a broken feature**.

| checkpoint | gate | alpha | flights | episodes |
|---|---|---|---|---|
| `g2_pass_glide` | sliding tau 0.30 | 0.10 | 2 | `g2_pass_glide_wild`, `g2_pass_glide_wild2` |
| `g2_a005t10_glide` | sliding tau 0.10 | 0.05 | 1 | `g2_a005t10_glide_wild` |

## Why they go

`@glide_rate` was one signed column and it was wrong twice (devlog
2026-08-26 22:45). These two are the **first** failure:

> Fitted on the real training set, the raw rate gives mean -73.9 / std 470.8
> — the booster tail drags both outside the bulk. Everything the column
> existed for then collapsed into **0.04 sigma**, and the ORDERING inverted:
> a hard wall impact read z -0.03 while steady speed read +0.16, so an impact
> was *closer to zero* than not decelerating.

The user diagnosed the symptom from the flights before it was measured:
*"hesitant to full rotation when need to change direction... feels like speed
affects the decision there worth checking whether it's normalized
correctly"* (`g2_a005t10_glide_wild` review).

Superseded the same evening by the `signed log1p` rebuild (`*_glide2`, kept in
`policies/`), and then by the `@glide_decel` + `@boost` split (`g3_*`), which
removed the amplitude artifact entirely:

    |yaw| after a speed spike / that flight's baseline
      g2_pass_glide2       3.09   signed rate (log1p)
      g2_a005t10_glide2    4.54   signed rate (log1p)
      g2_pass_slide        0.66   no glide column at all
      g3_pass_split        0.72   split columns
      g3_nopass_split      0.59   split columns

The raw-rate pair was never measured on that ratio — it was replaced before
the metric existed. What is on record for them is the live read above and
`g2_pass_glide_wild2`: *"still lost 2 recovers there, worse than first test
mid-end part, okayish in general still bad run"*.

## Kept deliberately

`g2_pass_glide2` and `g2_a005t10_glide2` stay in `policies/`. They are the
signed-log1p pair that carries the **four-course alpha 0.1 vs 0.05 standing**
(vakthros 12.0/12.6, wild 13.65/13.7, azure 12.4/20.6, river 29.7/35.5) and
the azure generalisation result (12.4% on a course with ONE training
episode). Their glide column is superseded, their comparison is not.

## Hard to reproduce?

No — full `feature_spec`, episode lists, seed and `git_sha` in each
checkpoint, against an intact detection set. `@glide_rate` is still
registered in `features_v2.py` (`_DERIVED`), so these still load and still
fly. One caveat for later: a checkpoint records the column *name*, not its
implementation — if `@glide_rate` is ever deleted or redefined, these two
become unreproducible without checking out `git_sha`
`ecdfaa2a9dfade34f23ded379f65873166a0fadd`.


## `retired_recovery_mix/`

*(no README)*


## `retired_v1_generation/`

# Retired: the v1 perception generation — 2026-08-26

Every policy trained against **v1 perception** (the `policy_cache` detection
rows, `features.py`, `FeatureConfig`), retired in one action after the v2
generation was flown. Moved, not deleted — a retired checkpoint is still the
only way to reproduce a flight recorded against it, and 17 of these were
never flown at all.

## What was kept

**`policy_fac_gateany_a01`** stays in `policies/`. It is the model of record:
5 flights, and after nine v2 flights on vakthros it is still TIED with the
best v2 model on takeover (8.8% vs 9.0%, two flights each). Nothing has
displaced it, so it remains the live baseline every comparison runs against.

## Why the rest go

- They read a feature vector v2 no longer produces. `policy/live.py`
  dispatches v1 checkpoints down the v1 path, so they still fly — but they
  are inputs to an architecture that has been replaced.
- 17 of 23 were **never flown**, and for cause: 10 are the null ablation
  round (12 models, total spread 0.039 rmse — nothing individually
  resolvable), 3 the next-attenuation variants (all worse than control),
  2 gate-any variants worse than plain gate-any, 2 diagnostics.
- Consensus fusion (`*_consensus`) was rejected on live evidence: no
  measurable advantage and worse feel everywhere.

## Roster, with flight counts

| checkpoint | flights |
|---|---|
| `policy_r40_facing` | 11 |
| `policy_fac_gateany` | 4 |
| `policy_fac_no_next` | 4 |
| `policy_fac_base` | 2 |
| `policy_hybrid_r40` | 2 |
| `policy_fac_consensus` | 0 |
| `policy_fac_gateany_consensus` | 0 |
| `policy_fac_gateany_half` | 0 |
| `policy_fac_geom_only` | 0 |
| `policy_fac_no_age` | 0 |
| `policy_fac_no_conf` | 0 |
| `policy_fac_no_curfresh` | 0 |
| `policy_fac_no_curfresh_next` | 0 |
| `policy_fac_no_next_meta` | 0 |
| `policy_fac_no_uvrate` | 0 |
| `policy_fac_nxt_half` | 0 |
| `policy_fac_nxt_quarter` | 0 |
| `policy_fac_nxt_xyconf` | 0 |
| `policy_fac_scale` | 0 |
| `policy_fac_scale_cur` | 0 |
| `policy_fac_tau_only` | 0 |
| `policy_fac_uv_facing` | 0 |
| `policy_fac_uv_only` | 0 |

## If you need one back

Move the `.pt` back into `policies/`. Nothing rewrites these files and the
checkpoint carries its own `feature_config` + normalization, so it loads and
flies exactly as before. `tests/test_policy_live_v2.py` was repointed at
`policy_fac_gateany_a01` so the v1-still-loads regression guard survives the
retirement — that guard exists because the `vec_keep` persistent-buffer bug
broke precisely these checkpoints on 2026-08-25.


## `retired_v2_prefold/`

# Retired: the pre-fold v2 generation — 2026-08-26

All 14 `v2_*` checkpoints, the 2x2x3 vector/gate/detections round of
2026-08-26 01:45-02:05. 607 MB, moved not deleted — a retired checkpoint is
still the only way to reproduce a flight recorded against it, and 5 of these
were flown 10 times between them.

## Why they go

They are the same vectors trained on **less data**. Every one was fitted on
the pre-fold set: **35,481 train chunks against an 846-chunk holdout**. The
gen2 retrain (`g2_*`, 2026-08-26 16:06 onward) folded in 83 takeover episodes
and reached **51,880 / 4,044** on the identical `feature_spec`, identical
gate profile, identical detection set
(`density_lb050_p098_pk050_cur020_nex040`) and identical horizon.

The fold is the one effect that reproduced across both flown courses
(devlog 2026-08-26 19:00):

    generation      yaw reversals/s      commanded |yaw|
    v2 (this dir)      1.06 - 1.68           68 - 75
    g2 (folded)        0.73 - 0.93           30 - 40

`g2_pass_slide` posted 0.74 yawrev on vakthros — the best ever recorded on
that course, beating `v2_min_slide_mid`'s 0.88, which had held the record.
On wild, `g2_pass_wild` took 6.3% against `ev4_pass_wild`'s 8.2%.

**Their holdout RMSE (2.58-2.71) is not comparable to gen2's (1.58-1.61)** —
different holdout episodes, different chunk count. Do not put the two columns
in one table.

## Roster, with flight counts

| checkpoint | dim | gate | alpha | flights | episodes |
|---|---|---|---|---|---|
| `v2_pass_slide_mid` | 16 | sliding tau 0.30 | 0.10 | 3 | `ev4_pass_wild` (8.2%), `ev4_slide_a01_vakthros` (6.3%), `ev4_slide_a01_vakthros2` (11.6%) |
| `v2_pass_slide_a00_mid` | 16 | sliding tau 0.30 | 0.00 | 2 | `ev4_a00_wild`, `ev4_slide_a00_vakthros` (12.9%) |
| `v2_min_slide_mid` | 13 | sliding tau 0.30 | 0.10 | 2 | `ev4_min_wild` (13.8%), `ev4_minmid_vakthros` (13.7%) |
| `v2_min_slide_none` | 13 | sliding tau 0.30 | 0.10 | 2 | `ev4_minnone_vakthros` (12.3%), `ev4_minnone_vakthros2` (15.8%) |
| `v2_pass_slide_a00_none` | 16 | sliding tau 0.30 | 0.00 | 1 | `ev4_a00none_vakthros` (21.0%) |
| `v2_like1_any_mid` | 17 | any tau 0.30 | 0.10 | 0 | |
| `v2_like1_any_none` | 17 | any tau 0.30 | 0.10 | 0 | |
| `v2_like1_slide_mid` | 17 | sliding tau 0.30 | 0.10 | 0 | |
| `v2_like1_slide_none` | 17 | sliding tau 0.30 | 0.10 | 0 | |
| `v2_min_any_mid` | 13 | any tau 0.30 | 0.10 | 0 | |
| `v2_min_any_none` | 13 | any tau 0.30 | 0.10 | 0 | |
| `v2_pass_any_mid` | 16 | any tau 0.30 | 0.10 | 0 | |
| `v2_pass_any_none` | 16 | any tau 0.30 | 0.10 | 0 | |
| `v2_pass_slide_none` | 16 | sliding tau 0.30 | 0.10 | 0 | |

The 9 unflown ones are the arms the round rejected on measured evidence:
the **`any` gate** (sliding won 6/6 offline and is the only reproducible live
effect of the round), the **`none` detection set** (fires on 42-47% of empty
frames; bottom two on takeover), and the `like1` vector (the v1-shaped
17-column spec with `confidence`/`extent`, never carried forward).

**The `min` (MINIMAL) vector was never retrained on the folded set.** It is
the one axis this directory closes rather than supersedes: the 2026-08-26
04:10 verdict was "vector: unresolved", and gen2 answered it by moving to the
passage spec rather than by re-running MINIMAL. If MINIMAL is ever revisited,
these four are the only measurements of it that exist.

## Hard to reproduce?

No. Every checkpoint carries its own `feature_spec`, `train_episodes`,
`holdout_episodes`, normalization, seed and `git_sha`, and the detection set
it was built from (`density_lb050_p098_pk050_cur020_nex040`) is intact and
md5-checked against `yolo_2class.pt` + `heads/dino_head_{current,next}.pt`,
all of which stay in place.

## If you need one back

Move the `.pt` back into `policies/`. Nothing rewrites these files.

`tests/test_policy_live_v2.py` pointed its two real-checkpoint guards at
`v2_pass_slide_mid` and is `skipif`-guarded on the file existing, so this
move would have made them **silently skip**. Repointed at `g3_pass_split`
(the model of record) and verified to RUN, not skip — 22 passed, 0 skipped.
A skipif that quietly stops running is how the `vec_keep` persistent-buffer
bug those guards exist for comes back.


## `retired_vec_embed/`

*(no README)*


## `session_2026-08-25/`

# session 2026-08-25 — knob round

Single-variable variants of `policy_hybrid_r40`, all sharing its recipe and
scored on the recovery holdout (`dag_vakthros` + `dag_river_rapids`, 553
chunks, two unseen courses).

Results and reasoning: `docs/results/2026-08-25_knob_round.md`.
Knob rationale: `docs/devlog.md`, entry "input/knob round".

    policy_r40_facing    + measured yaw rate (23-d)   BEST offline, 1.618
    policy_r40_vec512    vec_embed 512               1.637
    policy_r40_vec256    vec_embed 256               1.662
    policy_r40_ctl2      matched control (21-d)      1.665
    policy_r40_a03       image passthrough 0.3       1.752
    policy_r40_a07       image passthrough 0.7       1.834
    policy_hybrid_r40_lean  19-d, dead cols dropped  1.684
    policy_hybrid_r40_ctl   its matched control      1.660

The mainline `policy_hybrid_r40` stays in the parent directory - it is the
model with live evidence behind it, and nothing here has been flown yet.


## `stash_passthrough/`

*(no README)*

