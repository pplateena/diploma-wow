# docs/

Thirteen live documents, in four groups. **`PROJECT.md`** (repo root) is the
source of truth for scope, architecture and current phase; nothing here
overrides it.

Anything retired is under **`deprecated/`** — its README is a lifecycle index
(what each document was, when it was last touched, whether it was used, when it
stopped), deliberately not a summary of contents. Nothing in there is current.

---

## How the system works — specs

What a component *is* and what its data *contains*. Read before changing one.

| doc | covers |
|---|---|
| `PERCEPTION_V2.md` | The perception contract: `Frame → Observation → Decision → Detection`. Cited by `src/mountnav/perception_v2/` |
| `VECTOR_BRANCH.md` | The vector branch — inputs, path, and the measured weighing behind the 18 columns |
| `SPEED_RULE_CHEATSHEET.md` | **Source of truth for the speed-control mechanic**, across both recording and live control. Verified against `speed_control.py` |
| `LIVE_CONTROL_UI.md` | Every field, checkbox and button of `live_control_ui`, with defaults |
| `RECORDER_FREEZE.md` | **The frozen episode format for the `atlas` stage.** The join anchor (`game_time`, never `seq`, never row position), sparse takeover episodes, raw frames this round, and the raw-as-staging tier rule. Changing anything in it invalidates every atlas episode |
| `TAKEOVER_DATA.md` | What a policy recording stores — the two definitions of "takeover", the invariants, and the deg/s vs raw-counts unit trap |

## How to produce data — procedures

Followed at the keyboard, with the game running.

| doc | covers |
|---|---|
| `LABELING.md` | The labelling contract. Axis A (occlusion) is live; **axis B (traversability) is parked** — see the note in the file before investing in it |
| `EVAL_PROTOCOL.md` | Eval runs: minimal, identical intervention so the measurement is about the policy, not the pilot |
| `DAGGER_PROTOCOL.md` | DAgger runs: maximal useful intervention to manufacture recovery states. **Recording only** — its training recipe was removed as unsafe |

**Never mix eval and DAgger runs in one analysis.** They want opposite
behaviour by design; that is the whole reason both documents exist.

## How to judge results — measurement

| doc | covers |
|---|---|
| `METRICS.md` | The consolidated metric record: definitions, validation, and what each one decided. **Read before quoting any takeover number** — compaction rewrites `policy.jsonl`, and a rate read from it was wrong by 14x |
| `FLIGHT_CARD_FORMAT.md` | The mandated card shape — a table of flights, predictions written *before* flying, never edited afterwards. Also the index of current and retired cards |
| `G5_FLIGHT_CARD.md` | The only current flight card: the gen5 models on the rebuilt dataset |
| `flight_reviews.md` | **Written by the live UI, not by hand** (`REVIEW_LOG` in `actuation/ui.py`). 90 flight reviews. Deleting it would make the UI silently recreate an empty one |

## The record

`devlog.md` — chronological, 12k lines. What was tried, what the numbers were,
what was decided. **Append only; never retro-edit an entry.** It refers to many
documents at their pre-2026-09-02 paths, on purpose — rewriting those would
falsify the record. Add a `deprecated/<group>/` prefix when following one.

---

## Where does a new document go?

The point of the four groups, more than navigation:

- Describes **what something is or contains** → *specs*.
- Describes **what you do, in order, to produce something** → *procedures*.
- Describes **how to tell whether a result is real** → *measurement*.
- Records **what happened on a date** → the devlog, not a new file.

If it fits none of these, it is probably a working note, and working notes have
a poor history here — `during_perceptionv2_redesign.md`, `LABELING_SESSION.md`
and `TEST_AUDIT.md` are all in `deprecated/` because they described a moment
rather than a thing. Prefer a devlog entry.

**Two rules that kept being broken:**

1. **A document is a claim until verified against the code.** Four of these
   were checked on 2026-09-02 and `SPEED_RULE_CHEATSHEET.md` had six material
   errors, including one stated emphatically and false. Prefer, in order: what
   the code does now > what the artifacts measure > what a document says.
2. **When a document moves, repair the references in the same pass.** A rename
   left 15 references across `src/` and `tests/` pointing at nothing for weeks,
   and nobody noticed because a dangling markdown link fails silently.

## Layout

These live flat rather than in per-group directories. The grouping above is the
boundary; promote it to real folders when `docs/` next passes ~20 files. At
thirteen, an index costs nothing and a move costs another reference-repair pass
— of which this cleanup already needed four.
