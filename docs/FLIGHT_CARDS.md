# Flight cards

Append-only. One dated section per test; its Results go underneath it.
Shape: `docs/FLIGHT_CARD_FORMAT.md`. Written by the `flight-card` skill.

---

## 2026-09-10 — G6: `g6_baseline` first flight

| policy | record name | what to look for | expected |
|---|---|---|---|
| `atlas/policies/g6_baseline` | `g6_wildStalom_default_eval1` | Does it fly a course it has never seen, and how does it fail? | Takeover 12–25%, commit ≥ 28, 0–3 policy losses, no unattended finish, like clean-optimal-only `g5_optonly` (17.9%, 33.2, 0 losses here). Unexpected either way is acceptable: first flight. |
| `atlas/policies/g6_baseline` | `g6_wildStalom_default_eval2` | Same, second flight for the claim. | Same. |

### Results

Flown 2026-09-10. The first flight was recorded as `g6_wildStalom_default_eval`, with
no `1`, and renamed to the card's name afterwards.

| flight | race_s | tko% | commit | loss P/H | yawrev/s | slow% |
|---|---|---|---|---|---|---|
| `g6_wildStalom_default_eval1` | 73.5 | 14.8 | 26.3 | 0/1 | 0.75 | 3.1 |
| `g6_wildStalom_default_eval2` | 89.1 | 12.6 | 29.4 | 0/1 | 0.65 | 11.8 |

**Review, both flights:**
- Very reactive on rings; good in tight sectors where the turn has to be
  aggressive.
- Good current→next transitions; commits to the correct ring; good detection.
- **No recovery.** Once off, it flies in a straight line.
- Some checkpoints felt like course memory, on both flights.

**Leak check** (driver): the policy's training set has 0 Stalom episodes. The
hybrid detectors it flies with were trained on 64 labelled Stalom frames
(`ev2_facbase_wild`, `ev2_facing_wild`, `run22`). `wild_preserve_circuit`, a
policy training course, is 138 yd away.

**Expectations:**
- Takeover 12–25%: **held** (14.8, 12.6).
- Commit ≥ 28: **wrong on one flight** (26.3, then 29.4).
- Policy losses 0–3: **held** (0, 0).
- No unattended finish: **held**.

---

## 2026-09-10 — G6 mode models: default-only vs reverse-only

| policy | record name | what to look for | expected |
|---|---|---|---|
| `atlas/policies/g6_default_only` | `g6_wildStalom_default_eval3` | Trained in this direction, on half `g6_baseline`'s data: does it fly like the baseline did? | Takeover 12–20%, commit 26–30, no recovery; the same recipe as `g6_baseline` (14.8/12.6%) and offline nearly tied (rmse 0.738 vs 0.726). |
| `atlas/policies/g6_reverse_only` | `g6_wildStalom_default_eval4` | Never trained in this direction: does it still take the right ring and turn? | Takeover 15–25%, gentler yaw than default-only; offline it's the weakest, with the lowest yaw amplitude (0.53). Unexpected either way is acceptable. |
| `atlas/policies/g6_default_only` | `g6_wildStalom_default_eval5` | Same as eval3, second flight. | Same as eval3. |
| `atlas/policies/g6_reverse_only` | `g6_wildStalom_default_eval6` | Same as eval4, second flight. | Same as eval4. |

### Results

Flown 2026-09-10, alternating the two models (the card predates the
back-to-back ordering rule).

| flight | policy | tko% | commit | \|yaw\| | slow% | loss P/H |
|---|---|---|---|---|---|---|
| `g6_wildStalom_default_eval3` | `g6_default_only` | 11.9 | 28.3 | 18.56 | 9.1 | 0/0 |
| `g6_wildStalom_default_eval5` | `g6_default_only` | 8.8 | 30.7 | 18.92 | 9.0 | 0/0 |
| `g6_wildStalom_default_eval4` | `g6_reverse_only` | 12.2 | 31.0 | 18.50 | 4.0 | 0/0 |
| `g6_wildStalom_default_eval6` | `g6_reverse_only` | 15.6 | 25.9 | 15.15 | 26.1 | 0/0 |

**Review, `g6_default_only`:**
- Close to the full model, marginally worse; the second flight was the better run.
- The same "course memory" feel at the same checkpoints.
- Slightly hesitant with two rings in view. Less reactive, but took some good
  decisions on the real optimal line, leading to near-misses.
- No recovery. "If it had recovery behaviour it would be 0% takeover — the same
  for all gen6 no-DAgger models."

**Review, `g6_reverse_only`:**
- Felt better than default-only and worse than the combined model; reactive,
  similar to combined.
- Hesitant with multiple detections. Close misses, which made takeovers longer:
  a recovery often needed two takeovers instead of one.
- Second flight worse. It tends to fly straight into obstacles (a terrain
  pillar), and raises the camera at walls it has to climb over.
- Both mode models bias toward turning right when they lose detection.

**Expectations:**
- default-only, takeover 12–20%: **wrong**, lower (11.9, 8.8).
- default-only, commit 26–30: **held** on eval3 (28.3), **wrong** on eval5 (30.7).
- default-only, no recovery: **held**.
- reverse-only, takeover 15–25%: **wrong** on eval4 (12.2), **held** on eval6 (15.6).
- reverse-only, gentler yaw than default-only: **held** on eval6 (15.15), **wrong** on eval4 (18.50 vs 18.56, level).

---

## 2026-09-16 — G6 clean+DAgger: natural mix vs DAgger weighted to 30% — stage: atlas

| policy | record name | what to look for | expected |
|---|---|---|---|
| `g6_clean_dag` | `g6_wildStalom_default_eval7` | When it drifts off the line, does it steer back on its own before you take over? | Takeover 8–15%, below `g6_baseline`'s 14.8/12.6, with shorter takeovers; commit 26–30. DAgger is only 9.7% of its chunks, so the recovery effect may be weak. |
| `g6_clean_dag` | `g6_wildStalom_default_eval8` | Same as eval7, second flight. | Same as eval7. |
| `g6_clean_dag_w30` | `g6_wildStalom_default_eval9` | Is the recovery stronger, and does the extra turning show up as overcorrection or weaving on straights? | Takeover 6–15%; \|yaw\| above `g6_clean_dag`'s, since offline yaw amplitude rose 0.62 → 0.70 and pitch 0.44 → 0.64. Offline it is the worst of the three (rmse 0.766), so unexpected either way is acceptable. |
| `g6_clean_dag_w30` | `g6_wildStalom_default_eval10` | Same as eval9, second flight. | Same as eval9. |

### Results

Flown 2026-09-16, 20:23–20:39, back to back. The course field was left blank,
so none of the four is registered in the plan.

| flight | policy | race_s | tko% | commit | \|yaw\| | yawrev/s | slow% | loss P/H |
|---|---|---|---|---|---|---|---|---|
| `g6_wildStalom_default_eval7` | `g6_clean_dag` | 142.2 | 11.7 | 27.8 | 17.73 | 0.64 | 14.2 | 2/0 |
| `g6_wildStalom_default_eval8` | `g6_clean_dag` | 99.5 | 9.0 | 22.9 | 19.75 | 0.86 | 8.3 | 1/1 |
| `g6_wildStalom_default_eval9` | `g6_clean_dag_w30` | 132.6 | 7.0 | 18.9 | 27.01 | 1.43 | 26.3 | 3/0 |
| `g6_wildStalom_default_eval10` | `g6_clean_dag_w30` | 130.7 | 7.1 | 29.9 | 31.23 | 1.05 | 17.5 | 3/0 |

For reference, `g6_baseline` (eval1/eval2): race 73.5/89.1 s, takeover
14.8/12.6%, commit 26.3/29.4, |yaw| 19.81/19.08, yawrev/s 0.75/0.65, loss 0/1.

From `ring_eval.py` (DP passage; all ten flights pass all 25 rings within
15.5 yd). Categories are out of the onsets that have a target ring: 18 of
`w30`'s 19, because eval10's last onset came after the final ring.

| model | onsets | behind-far | behind-near | glide/speed loss | hand-back → next onset, median | held segments, time vs reference | held segments, median mean distance |
|---|---|---|---|---|---|---|---|
| `g6_baseline` | 24 | 12 | 1 | 0/2 | 4.6 s | 1.13× | 3.3 yd |
| `g6_clean_dag` | 23 | 17 | 2 | 1/1 | 6.7 s | 1.42× | 4.0 yd |
| `g6_clean_dag_w30` | 19 | 7 | 3 | 2/1 | 8.1 s | 1.98× | 6.0 yd |

- **Takeover ticks** (`score_eval.py`): the policy's yaw magnitude relative to
  the operator's rose from 0.16/0.19 (baseline) to 0.35/0.17 (`g6_clean_dag`)
  and 0.33/0.28 (`g6_clean_dag_w30`). The within-takeover gap closes more
  slowly for `w30`: divY −99/−106 %/s against −201/−165.
- **Race time roughly doubled** against every earlier eval flight (73–91 s).
  All four flights were allowed to go far off the route before rescue, so the
  operator intervened differently from eval1–6; takeover% is not comparable
  across the two sessions.

**Review, `g6_clean_dag`:**
- Recovery is weak: slow to start moving the camera, often turns the wrong
  way, and rarely gets back on its own.
- Some recovery patterns show up: it gains altitude, and drops the camera
  when looking at the sky.
- With the ring on screen, as good as before.
- eval8 was better: a good first quarter and an acceptable third. It missed the
  low-altitude, hard-terrain middle. Recovery worked several times early on.
- After hitting a wall it turns enough to get moving again, then stops turning
  and flies straight along the wall; this happened near the finish line.

**Review, `g6_clean_dag_w30`:**
- Aggressive recovery: it starts late, then turns very hard, and changes direction.
- It sometimes still flies straight on after losing the ring.
- eval9 nearly solved the very hard middle section. On the last quarter the speed
  rule misbehaved, and it spun fully around after hitting a wall.
- eval10: "best ever patterns of recovery behavior". It solved the middle
  after going fully off the route, and did not hit the last wall ("best seen
  recovery behavior off holdout course").
- Very good with the ring present. "Genuinely very promising behaviour."

**Expectations:**
- `g6_clean_dag`, takeover 8–15% and below `g6_baseline`: **held** (11.7, 9.0).
- `g6_clean_dag`, shorter takeovers: **wrong**. Takeover seconds per onset rose
  to 1.13/1.13 s from the baseline's 0.92/0.94.
- `g6_clean_dag`, commit 26–30: **held** on eval7 (27.8), **wrong** on eval8 (22.9).
- `g6_clean_dag_w30`, takeover 6–15%: **held** (7.0, 7.1).
- `g6_clean_dag_w30`, |yaw| above `g6_clean_dag`'s: **held** (27.01/31.23
  against 17.73/19.75).

---

## 2026-09-16 — G6 DAgger mix: `w30` on a training course, `w50` on the holdout — stage: atlas

Leave the plan course field **blank** on all four, so no eval is registered.

| policy | record name | what to look for | expected |
|---|---|---|---|
| `g6_clean_dag_w30` | `g6_vakthros_default_eval15` | On a course it trained on, both clean and DAgger: does the recovery seen on the holdout also show here, and does it weave on the straights? | Takeover 4–10%, like its Emberflow flights (5.1/4.9%); \|yaw\| 20–31 and yaw reversals ≥ 0.95/s, like every `w30` flight so far. |
| `g6_clean_dag_w30` | `g6_vakthros_default_eval16` | Same as eval15, second flight. | Same as eval15. |
| `g6_clean_dag_w50` | `g6_wildStalom_default_eval17` | Does more DAgger weight recover more than `w30` did on eval9/10, or just weave more? | Takeover 5–12%, around `w30`'s 7.0/7.1%; \|yaw\| above `w30`'s 27.0/31.2 and yaw reversals above 1.05/s, since offline yaw amplitude rose 0.70 → 0.83. Offline it is the worst model yet (rmse 0.816, pitch worse than predicting zero), so unexpected either way is acceptable. |
| `g6_clean_dag_w50` | `g6_wildStalom_default_eval18` | Same as eval17, second flight. | Same as eval17. |

### Results

Flown 2026-09-16. The first `g6_wildStalom_default_eval18` and an `eval19`
were deleted by the owner after something bugged, and eval18 was flown again.
`g6_uktulut_default_eval19` was added outside the card and has no expectation.
eval15–17 were compacted (pad 30) before scoring; the scorers read only ticks
and policy rows, so this changes no number.

| flight | policy | race_s | tko% | commit | \|yaw\| | yawrev/s | slow% | loss P/H | hz |
|---|---|---|---|---|---|---|---|---|---|
| `g6_vakthros_default_eval15` | `g6_clean_dag_w30` | 128.9 | 11.8 | 18.2 | 17.50 | 0.96 | 29.4 | 3/0 | 42.3 |
| `g6_vakthros_default_eval16` | `g6_clean_dag_w30` | 124.0 | 7.0 | 24.6 | 26.88 | 1.09 | 18.9 | 3/0 | 42.9 |
| `g6_wildStalom_default_eval17` | `g6_clean_dag_w50` | 106.7 | 4.8 | 34.0 | 43.76 | 1.29 | 19.3 | 4/0 | **35.5** |
| `g6_wildStalom_default_eval18` | `g6_clean_dag_w50` | 114.9 | 8.5 | 19.6 | 26.93 | 1.37 | 38.3 | 3/0 | 43.0 |
| `g6_uktulut_default_eval19` | `g6_clean_dag_w50` | 92.0 | 9.1 | 18.6 | 28.06 | 1.51 | 16.1 | 2/1 | 43.8 |

eval17 recorded at 35.5 Hz against 41–44 Hz on every other g6 eval flight. The median
tick gap is normal (23.6 ms); the rate drop is 55 stalls of 236–488 ms (21.9 s
in total), growing denser in the second half, 48 of them starting on
policy-held ticks. No other g6 eval flight has more than one. Weighted by time
instead of rows, eval17's takeover is 6.14%, not 4.8%. 5 of `w50`'s 7
ahead-undetected onsets are on eval17. The cause was not investigated.

Holdout, from `ring_eval.py` (all flights pass all 25 rings; eval17's largest
closest approach is 23.3 yd, the widest of the twelve):

| model | onsets | behind-far | ahead-undetected | hand-back → next onset | held time vs reference | held distance | stable dropout turns right |
|---|---|---|---|---|---|---|---|
| `g6_baseline` | 24 | 12 | 4 | 4.6 s | 1.13× | 3.3 yd | 48% |
| `g6_clean_dag_w30` | 19 | 7 | 3 | 8.1 s | 1.98× | 6.0 yd | 68% |
| `g6_clean_dag_w50` | 17 | 6 | 7 | 9.2 s | 1.61× | 4.9 yd | 26% |

- `w50` turns left after losing the ring on 20 of 28 stable events; eval18
  alone is 11 of 12. Its prior over all its turning is 34% right.
- Takeover ticks: policy yaw relative to the operator's is 0.16/0.30 for
  `w50` (eval17/18), against `w30`'s 0.33/0.28.

**Review, `g6_clean_dag_w30` on Vakthros:**
- eval15 felt bad, possibly a bad run; it tried to recover, but the spots are
  very hard to recover from. Needs a retry.
- eval16 felt much better: not bad at avoiding obstacles in the hard middle,
  very reactive, "at the top of what I've witnessed" though not the best run.
- A known difficulty with deliberately losing a lot of altitude: it lines up
  the rotation but not enough altitude.
- Bad detection at the start causes misbehaviour, similar to old models.

**Review, `g6_clean_dag_w50`:**
- eval17: very aggressive on recoveries, with some really good ones.
  "Probably best ever seen recovery." Generally not bad.
- eval18: very aggressive, so sometimes very good on recoveries, but very
  unstable because of that.
- eval19 (Uktulut, a training course): very unstable, does not remember the
  course well, only sometimes very aggressive course-related turns. "Genuinely bad."

**Expectations:**
- `w30` Vakthros, takeover 4–10%: **wrong** on eval15 (11.8), **held** on eval16 (7.0).
- `w30` Vakthros, |yaw| 20–31: **wrong** on eval15 (17.50), **held** on eval16 (26.88).
- `w30` Vakthros, yaw reversals ≥ 0.95/s: **held** (0.96, 1.09).
- `w50` holdout, takeover 5–12%: **wrong** on eval17 (4.8, lower), **held** on eval18 (8.5).
- `w50` holdout, |yaw| above `w30`'s: **held** on eval17 (43.76), **wrong** on
  eval18 (26.93, level with eval9's 27.01).
- `w50` holdout, yaw reversals above 1.05/s: **held** (1.29, 1.37).

---

## 2026-09-19 — G6 levers: does anything beat `w30`, and is the turn bias fixable — stage: atlas

Six flights, three models, holdout course. **`g6_clean_dag_w30` is re-flown in
the same session as the control**: eval9/eval10 were flown with much later
rescues (race 130 s against the usual 73–91 s), so their takeover% is not
comparable to a normal session. Fix one rescue rule for all six — suggested:
take over once the ring has been behind the aircraft for ~2 s, or on a wall —
and keep the plan course field blank so nothing registers in the plan.

| policy | record name | what to look for | expected |
|---|---|---|---|
| `g6_clean_dag_w30` | `g6_wildStalom_default_eval20` | The control for this session's rescue rule. Does it repeat eval9/eval10's recovery at a normal rescue distance? | Takeover 7–13%, above eval9/10's 7.0/7.1 because rescues come sooner; \|yaw\| 27–31, yaw reversals ≥ 1.0/s; recovery attempts present but weaving on straights. |
| `g6_clean_dag_w30` | `g6_wildStalom_default_eval21` | Same as eval20, second flight. | Same as eval20. |
| `g6_w30_hist4` | `g6_wildStalom_default_eval22` | Four ticks of feature history instead of one. Does the extra context steady it without losing the recovery? | Takeover at or below `w30`'s, yaw reversals BELOW `w30`'s, and recovery still attempted. Offline it is the only lever that recovered the clean baseline's error (0.728 vs 0.766) while keeping recovery-sized amplitude (0.69). If it flies smoother and still recovers, it is the new reference. |
| `g6_w30_hist4` | `g6_wildStalom_default_eval23` | Same as eval22, second flight. | Same as eval22. |
| `g6_w30_lastuv` | `g6_wildStalom_default_eval24` | It is told where the ring was last seen on screen. When it loses the ring, does it turn the RIGHT way more often? | The direction it turns after a loss should follow the ring's last side rather than a fixed hand. `w30` went right on 68% of stable dropout events regardless of where the ring went; anything near 50/50 by direction but higher by correctness is the win. Takeover similar to `w30`. |
| `g6_w30_lastuv` | `g6_wildStalom_default_eval25` | Same as eval24, second flight. | Same as eval24. |

Not flown on this card, and why: `g6_w30_balanced` (balancing added only 983
chunks of 83,620 — the mix was barely lopsided, so there is little to see),
`g6_w30_evaltko` (the eval takeovers are 0.9% of the mix), `g6_w30_smooth`
(worth flying only if `hist4` does NOT fix the weaving — they target the same
complaint, and one axis at a time), `g6_clean_dag_w40` (the 30 → 50% trend is
already judged; 40% adds a point, not an answer).
