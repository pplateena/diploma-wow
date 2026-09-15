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
