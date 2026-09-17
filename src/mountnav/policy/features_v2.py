"""Feature vectors for the perception_v2 policy — a flat read, nothing else.

v1 (`features.py`) built the vector *and made the perception decision*: it
ran coherence, de-duplication, class arbitration and YOLO-else-head fusion
inside `_detection_block`, so "what did the policy see" could only be
recovered by re-running the policy. perception_v2 moved all of that into
`select.py`, which means this module has exactly one job left:

    a decided detection + telemetry  ->  a flat float32 row

**There is no processing here.** No fallback, no fusion, no de-duplication,
no coherence, no confidence comparison, no zero-order hold, no age, no
clipping, no unit scaling. Every one of those is either a decision (it
belongs upstream, in `select.py`, where it is recorded) or a magic number
(it belongs in a `Provenance` entry, not in a feature builder). If a column
here does arithmetic, that arithmetic is its whole reason to exist and it is
registered by name in `DERIVED` where it can be seen.

## The vector is data, not code

A column is named by the **path** to the number it reads:

    cur.uv.0        classes[cls="current"].uv[0]
    nxt.present     classes[cls="next"].present
    telem.glide_speed

So adding, removing or reordering inputs is editing a list of strings — on
the command line, or in a checkpoint's meta — and never editing this file.
A new field in `detections.jsonl` is readable the moment it is written,
with no code change at all. That is the property v1 lacked: every input
experiment there cost a `FeatureConfig` flag, a `_detection_block_dim`
branch, a `column_names` branch and a `_continuous_mask` branch, four
places that had to agree.

`FeatureSpec.columns` is a tuple of those strings and round-trips through
JSON, so a checkpoint records its input vector literally rather than as a
config that has to be replayed to be understood.

## Rows are plain dicts

The input is whatever `perception_v2.record.write_detections` wrote, read
back with `json.loads` — no import of `Detection`, no schema version to
keep in step. Telemetry may be a `Telemetry` dataclass or a dict; both are
read through the same accessor, so an episode's ticks and a JSON dump work
interchangeably.

## Missing is zero, and `present` is how you tell

A missing path reads 0.0. That is safe only because absence travels
separately: `cur.present` is 0 when the ring was not detected, and a `uv`
of (0, 0) is a legal screen position (dead centre). Any spec that includes
`cur.uv.*` without `cur.present` is asking the policy to distinguish
"centred" from "absent" and cannot — `FeatureSpec.validate()` says so.
"""
from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

#: Path prefix -> the `cls` of the detection block it addresses. Short names
#: because they end up in checkpoint meta and on command lines; the mapping
#: is here rather than inline so the class names stay in one place.
CLASS_ALIAS = {"cur": "current", "nxt": "next"}

#: A column is a flag (0/1) rather than a quantity if its last path segment
#: is one of these, or if it is a `telem.is_*`. Flags are NOT z-scored:
#: normalising a boolean turns "absent" into a nonzero number that varies
#: with the training mix, which is how a presence flag stops meaning
#: presence. Everything else is continuous.
FLAG_LEAVES = frozenset({"present", "fresh", "ok", "valid"})


def _flagged(name: str) -> bool:
    leaf = name.rsplit(".", 1)[-1]
    return leaf in FLAG_LEAVES or leaf.startswith("is_")


# ---------------------------------------------------------------------------
# reading a path out of a tick
# ---------------------------------------------------------------------------
def _get(obj, key: str):
    """One step of a path, over a dict, a dataclass or a sequence index."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    if isinstance(obj, (list, tuple)):
        try:
            return obj[int(key)]
        except (ValueError, IndexError):
            return None
    return getattr(obj, key, None)


def read_path(det: dict | None, telem, path: str) -> float:
    """The number at `path`, or 0.0 if anything along the way is missing.

    Absence is 0.0 rather than an error on purpose: a detection row legally
    has `uv: null` when nothing was found, and every consumer of that has to
    handle it. The presence flag is what carries the distinction; see the
    module docstring.
    """
    head, _, rest = path.partition(".")
    if head == "telem":
        node = telem
    elif head in CLASS_ALIAS:
        cls = CLASS_ALIAS[head]
        classes = (det or {}).get("classes") or ()
        node = next((c for c in classes if _get(c, "cls") == cls), None)
    else:
        node = det
        rest = path
    for part in rest.split(".") if rest else ():
        node = _get(node, part)
        if node is None:
            return 0.0
    if isinstance(node, bool):
        return float(node)
    if isinstance(node, (int, float)):
        return float(node)
    return 0.0


# ---------------------------------------------------------------------------
# derived columns: the only place arithmetic is allowed
# ---------------------------------------------------------------------------
class Derived:
    """A column that is not a plain read. Subclasses hold their own state.

    Kept as a named, per-column object rather than a shared state blob so
    that a stateful input is *visible* in the spec (`@facing_rate`) and its
    memory cannot be reached — let alone reset — by any other column. v1's
    single `_StreamState` per stream is what let a `next` sighting touch the
    `current` ring's age.
    """
    continuous = True

    def reset(self) -> None:
        """Called once per episode. State must not cross an episode
        boundary: the last tick of one run says nothing about the first
        tick of the next, and leaking it trains on a discontinuity that
        cannot occur live."""

    def read(self, t: float, det: dict | None, telem) -> float:
        raise NotImplementedError


class FacingRate(Derived):
    """Measured yaw rate, degrees/s, from telemetry `facing`.

    The one input measured to be worth more than every other column
    combined (devlog 2026-08-25 14:15) — it is proprioception, the only
    signal that tells the policy whether the character actually turned.

    Two pieces of arithmetic, both necessary rather than tuned:

    - **shortest signed arc**, because `facing` wraps at 360 and a turn
      through north would otherwise read as a 359-degree spin;
    - **recompute only on change**. The stated reason was that telemetry
      updates at ~20 Hz against 40-53 Hz capture, so an unchanged value meant
      "no new reading". **That premise is false** (2026-09-10, measured on 124,161 atlas in-race ticks - see devlog): 40% of heading
      changes land on the very next tick (a ~20 Hz cap would make that ~0%),
      `game_time` never repeats so every tick is a distinct game frame, and
      heading is a 16-bit field (360/65536 = 0.0055 deg), so at ~45 Hz a
      repeat means turning slower than ~0.25 deg/s. An unchanged heading is
      STRAIGHT FLIGHT.

    Between updates the last rate is held - so after a turn, this column keeps
    reporting that turn's rate through the straight segment that follows. On
    the atlas set it reports a held turn > 10 deg/s over an unchanged heading
    on 23.5% of in-race ticks (34.6% of the ticks whose heading did not
    change) - computed with this class itself. A first estimate of 39.6% was
    wrong: it divided by the last tick gap rather than by the time since the
    heading last changed, as `read` does. **Kept as-is deliberately**: every surviving
    checkpoint was trained on, and flies with, exactly this behaviour, so
    changing it in place would silently change their live inputs. A corrected
    rate must be a NEW column name. `@facing_fresh` reports whether
    THIS tick carried a new reading, so held and measured stay separable.
    NO clipping: a large rate is a large rate, and clipping it would turn a
    ring-switch-sized reading into a confident maximal one — the mistake
    `uv_rate` made in v1.
    """
    def reset(self) -> None:
        self._last: float | None = None
        self._last_t: float | None = None
        self._rate = 0.0

    def read(self, t: float, det, telem) -> float:
        facing = _get(telem, "facing")
        if facing is None:
            return self._rate
        facing = float(facing)
        if self._last is None or self._last_t is None:
            self._last, self._last_t = facing, t
        elif facing != self._last:
            # `is None`, NOT falsiness: `_last_t` is legitimately 0.0 on the
            # tick after an episode that starts its clock at zero, and
            # `self._last_t or t` collapses dt to 0 there and silently
            # reports "did not turn" for the whole run.
            dt = t - self._last_t
            if dt > 0:
                arc = (facing - self._last + 180.0) % 360.0 - 180.0
                self._rate = arc / dt
            self._last, self._last_t = facing, t
        return self._rate


def _block(det: dict | None, cls: str) -> dict | None:
    """This class's entry in a detection row, or None."""
    for c in (det or {}).get("classes") or ():
        if _get(c, "cls") == cls:
            return c
    return None


def _present(det: dict | None, cls: str) -> bool:
    b = _block(det, cls)
    return bool(b and b.get("present"))


class SinceSeen(Derived):
    """Seconds since this class was last detected. 0.0 while it is present.

    NOT v1's `age`. v1 held the last-known POSITION and aged it so the policy
    could coast on a stale target; this holds no position at all. It answers
    one question — how long ago — and it exists to be read together with
    `@<cls>.last_size`: a ring that was large and vanished a moment ago was
    almost certainly flown THROUGH, while a ring that was small and vanished
    was lost. That is the ring-transition signal, and it is the timing
    information `tau` was built for and failed to deliver (measured null,
    2026-08-25) because tau needs two clean consecutive detections to
    differentiate size, where this needs one detection and a clock.

    **Uncapped.** v1 clamped age at 2.0s with no measurement behind the
    number. A cap is a magic constant and, worse, it makes every long
    absence look identical to a two-second one. If the tail turns out to
    dominate normalization, that is a measurement to act on, not a constant
    to guess in advance.

    Before the first detection this reads 0.0, which is also what "present
    right now" reads. `@<cls>.seen` is what separates them — the module's
    standing rule that absence travels in its own flag.
    """
    def __init__(self, cls: str) -> None:
        self.cls = cls

    def reset(self) -> None:
        self._last_t: float | None = None

    def read(self, t: float, det, telem) -> float:
        if _present(det, self.cls):
            self._last_t = t
            return 0.0
        return 0.0 if self._last_t is None else max(t - self._last_t, 0.0)


class LogSinceSeen(SinceSeen):
    """`@<cls>.age` compressed by `log1p`: log(1 + seconds since last seen).

    Raw age has a heavy tail — measured 2026-08-26 on real episodes, p50 is
    0.00s and p90 is 0.54-2.65s, but p99 reaches 5.2-9.8s and the max is
    13.7s. Z-scoring that puts the column's whole scale in the hands of rare
    long absences and compresses the near-zero range this block exists to
    read: "the ring vanished a moment ago" and "the ring vanished a moment
    later" become the same number.

    `log1p` fixes it with **no parameter to choose**, which is why it is
    used instead of v1's 2.0s clamp. It is monotone (never reorders two
    ages), it maps 0 -> 0 exactly, it is very nearly linear where the signal
    lives (0.05s -> 0.049, 0.1s -> 0.095), and it squashes the tail
    (5s -> 1.79, 13.7s -> 2.69). A clamp instead makes every absence longer
    than the cap identical, which throws away the distinction between "lost
    it briefly" and "have not seen it all race".
    """
    def read(self, t: float, det, telem) -> float:
        return float(np.log1p(super().read(t, det, telem)))


class Recency(Derived):
    """Graded presence of a class: `exp(-age / tau)`, 1.0 fresh -> 0.0 long gone.

    **This is the sliding image gate** (user, 2026-08-26), and it needs no
    model code. `HybridPolicy.forward` computes

        img = img * (1 - (1 - gate_alpha) * present)

    where `present` is `max()` over the columns named by `gate_cols`. Nothing
    in that expression requires `present` to be 0 or 1 — point `gate_cols` at
    this column instead of at `cur.present` and the hard switch becomes a
    ramp:

        age 0.00s  recency 1.000  ->  image at gate_alpha (fully gated)
        age 0.10s  recency 0.717  ->  0.35     (tau = 0.30, alpha = 0.10)
        age 0.30s  recency 0.368  ->  0.67
        age 0.60s  recency 0.135  ->  0.88
        age 1.00s  recency 0.036  ->  0.97     (image effectively free)

    Why a ramp is the right shape here: measured 2026-08-26 over 181,613
    frames, 56-63% of detection gaps are only 1-3 frames long. A binary gate
    hands the image branch FULL control for a two-frame flicker and then
    takes it away again, 2-5 times a second — a discontinuity the policy
    cannot smooth over, arriving exactly during the multi-ring confusion the
    live reviews keep naming. A ramp barely opens for a flicker and opens
    fully only for the sustained blackouts (7% of gaps, but 43% of all blind
    frames on policy flights, up to 4 seconds), which is where the pixel
    branch genuinely is the better input.

    **`continuous = False`, which here means "do not z-score", not "boolean".**
    The gate reads this column straight out of the feature tensor and uses it
    as a multiplier, so it has to arrive in [0, 1]. Z-scoring would recentre
    it on the training mix and the gate would multiply by whatever fell out —
    the same reason the `fresh` flags carry norm (0, 1) by construction.

    `tau` lives in the column name (`@cur.recency:0.30`) so it is swept from
    a spec. It is NOT measured yet; nothing here justifies a particular
    value, and picking one silently is what this generation exists to stop.
    """
    continuous = False

    def __init__(self, cls: str, tau_s: float) -> None:
        if tau_s <= 0:
            raise ValueError(f"recency tau must be > 0, got {tau_s}")
        self.cls, self.tau_s = cls, float(tau_s)

    def reset(self) -> None:
        self._last_t: float | None = None

    def read(self, t: float, det, telem) -> float:
        if _present(det, self.cls):
            self._last_t = t
            return 1.0
        if self._last_t is None:
            return 0.0                      # never seen: image fully free
        return float(np.exp(-max(t - self._last_t, 0.0) / self.tau_s))


class LastSize(Derived):
    """Apparent size of the last detection of this class, held: sqrt(w*h).

    sqrt of the area rather than the area, so the number is a LENGTH and
    scales linearly with apparent diameter.

    Raw size was excluded from v1 on a sound objection — a half-visible ring
    looks smaller without being farther, so size is not distance. That
    objection does not apply to the use this column is for. It is not being
    asked how far the ring is; it is being asked, together with
    `@<cls>.age`, whether the ring that just disappeared filled the screen.
    A ring clipped by the screen edge to half its extent is still enormous
    compared to one three gates away, and the passage/loss distinction
    survives that bias comfortably.

    Held rather than zeroed because the whole point is to read it AFTER the
    ring is gone. While the ring is present it tracks the live value.
    """
    def __init__(self, cls: str) -> None:
        self.cls = cls

    def reset(self) -> None:
        self._size = 0.0

    def read(self, t: float, det, telem) -> float:
        b = _block(det, self.cls)
        if b and b.get("present") and b.get("extent"):
            w, h = float(b["extent"][0]), float(b["extent"][1])
            if w > 0 and h > 0:
                self._size = float(np.sqrt(abs(w) * abs(h)))
        return self._size


class LastUV(Derived):
    """Screen position of the last detection of this class, held, one axis.

    **The recovery-direction column** (2026-09-18). Measured over 123 holdout
    takeovers, the g6 models turn toward the true ring on only 56-69% of
    detection losses, and their default direction flips per model:
    `g6_clean_dag_w30` right on 68% of stable dropout events, `g6_clean_dag`
    and `g6_clean_dag_w50` left (41%, 26%). Nothing in `LIVE_BASELINE` says
    where the ring went: `@cur.recency` and `@cur.log_age` say *how long ago*,
    `@cur.last_size` says *how big*, and `cur.uv.*` is zero the moment it is
    gone. So the policy is guessing a direction, and each training run lands
    on a different bias.

    v2 dropped v1's held position deliberately (see the `age` note in the spec
    below): with a detector that declines often, a stale position invites the
    policy to coast on a target that is no longer there. That objection was
    about FOLLOWING a stale target. This is about which way to LOOK after the
    ring is gone, which is exactly the case the DAgger data now covers - so it
    is worth measuring rather than assuming, as its own A/B.

    Held at the last seen value (not zeroed, not decayed): the sign is the
    information. Pairs with `@<cls>.recency`, which says how much to trust it.
    """
    #: u is [-1, 1] from screen centre; a zero mean is not meaningful, and
    #: z-scoring it would move the "dead ahead" point off zero.
    continuous = False

    def __init__(self, cls: str, axis: int) -> None:
        self.cls, self.axis = cls, int(axis)

    def reset(self) -> None:
        self._uv = 0.0

    def read(self, t: float, det, telem) -> float:
        b = _block(det, self.cls)
        if b and b.get("present"):
            uv = b.get("uv")
            if uv is not None and len(uv) > self.axis:
                self._uv = float(uv[self.axis])
        return self._uv


class EverSeen(Derived):
    """1.0 once this class has been detected at least once this episode.

    Disambiguates `@<cls>.age` at 0.0: present-right-now versus
    never-seen-at-all. Without it the first seconds of a race are
    indistinguishable from perfect tracking.
    """
    continuous = False

    def __init__(self, cls: str) -> None:
        self.cls = cls

    def reset(self) -> None:
        self._seen = 0.0

    def read(self, t: float, det, telem) -> float:
        if _present(det, self.cls):
            self._seen = 1.0
        return self._seen


class FacingDelta(Derived):
    """Net signed heading change over the last `window_s` seconds, degrees.

    Answers "how far have I actually turned recently", where `@facing_rate`
    answers "how fast am I turning right now". They are different questions:
    a rate of 0 means the character is not turning *this instant*, which says
    nothing about whether it just completed a 90-degree turn.

    **Signed sum, never absolute** (user, 2026-08-26): turning right 70 then
    left 80 is a net 10 left, not a 150-degree event. Summing magnitudes
    would report violent movement for a correction that ended where it
    started — and correcting back is exactly what the recovery frames this
    policy fails on look like.

    **Sum of per-step arcs, not endpoint-minus-start.** The two agree for
    ordinary turns and disagree past half a rotation: a 370-degree spin has
    an endpoint difference of +10 and a path sum of +370. The path sum is
    the truthful one, and skyriding produces real spins.

    Accumulates only on a CHANGED reading, on the same premise as
    `@facing_rate` - that telemetry runs ~20 Hz, so a repeat is absence. The
    premise is false (see `FacingRate`): a repeat is stillness. Here it is
    harmless, because a genuinely unchanged heading contributes a zero arc
    whether it is skipped or summed, so the SUM is correct either way.

    The window is part of the column NAME (`@facing_delta:0.20`), so it is
    swept by editing a spec rather than by editing this file, and no default
    duration is baked in as a constant. During the first `window_s` of an
    episode the sum is over a partial window; at 0.2s and ~45Hz that is
    about nine ticks.
    """
    def __init__(self, window_s: float) -> None:
        if window_s <= 0:
            raise ValueError(f"@facing_delta window must be > 0, got {window_s}")
        self.window_s = float(window_s)

    def reset(self) -> None:
        self._last: float | None = None
        self._events: deque[tuple[float, float]] = deque()

    def read(self, t: float, det, telem) -> float:
        facing = _get(telem, "facing")
        if facing is not None:
            facing = float(facing)
            if self._last is None:
                self._last = facing
            elif facing != self._last:
                arc = (facing - self._last + 180.0) % 360.0 - 180.0
                self._events.append((t, arc))
                self._last = facing
        cutoff = t - self.window_s
        while self._events and self._events[0][0] < cutoff:
            self._events.popleft()
        return float(sum(a for _, a in self._events))


class GlideRate(Derived):
    """Rate of change of `telem.glide_speed`, units/s. Proprioception again.

    The policy already sees glide_speed and cannot see whether it is being
    LOST — the difference between a dive (fine) and bleeding speed into
    terrain (not fine). Two signatures the raw value cannot express, both
    measured over 80,946 human in-race ticks (2026-08-26):

        ordinary glide decay   p50  -5.6 /s
        hard deceleration      p1  -13.6 /s, p0.1 -86.8 /s  <- impact
        hard acceleration      p99 +14.0 /s, p99.9 +1411.6  <- booster/surge

    Both tails sit orders of magnitude off the median, so a wall hit and a
    booster pickup are separable without inventing a threshold — which is the
    point: the user's live reports of "kissed walls a lot" and speed
    management currently reach the policy through no input at all.

    **Compressed by `sign(x) * log1p(|x|)`, not clipped.** The raw rate is
    unusable as a z-scored input and this was measured, not guessed: fitted
    on the real training set it gives mean -73.9, std 470.8, because the
    +1411/s booster tail drags both far outside the bulk. Everything the
    column exists to express then collapses:

        raw      -5.6 (p50 decay)  ->  z +0.145
                -13.6 (p1 impact)  ->  z +0.128
                -86.8 (hard hit)   ->  z -0.027
                 +0.0 (steady)     ->  z +0.157
              +1411.6 (booster)    ->  z +3.155

    An impact, ordinary decay and steady speed land within 0.06 of each
    other — indistinguishable — while "steady" reads MORE positive than a
    wall strike. Only the booster is visible at all. (For scale,
    `@facing_rate` gives a normal 50 deg/s turn z +0.50, three times that
    entire range.) The user reported the symptom independently: models with
    this column were *"hesitant to full rotation when need to change
    direction... feels like speed affects the decision there worth checking
    whether it's normalized correctly"* (2026-08-26).

    `signed log1p` fixes it with NO parameter to choose — monotone, so it
    never reorders two rates; sign-preserving, so deceleration stays
    negative; and it compresses the tail rather than truncating it, which
    clipping would do (turning a discrete booster event into a confident
    maximal reading, the mistake `uv_rate` made in v1):

        -5.6 -> -1.89   -13.6 -> -2.68   -86.8 -> -4.47
        +14.0 -> +2.71  +1411.6 -> +7.25

    Same reasoning as `@cur.log_age`, and the same rejection of a cap.

    Held between readings. The stated reason - telemetry at ~20 Hz, so a
    repeat is "no fresh reading" - is false (see `FacingRate`). Holding is
    nonetheless roughly right HERE, for a different reason (2026-09-10, measured on 124,161 atlas in-race ticks - see devlog): 84% of speed
    changes land on the next tick and `glide_speed` resolves to 0.05, so a
    repeat is mostly a slow deceleration too small to register in one tick
    (median decel ~2/s = 0.044/tick), and the held rate is close to the
    truth.
    """
    def reset(self) -> None:
        self._last: float | None = None
        self._last_t: float | None = None
        self._rate = 0.0

    def read(self, t: float, det, telem) -> float:
        s = _get(telem, "glide_speed")
        if s is not None:
            s = float(s)
            if self._last is None or self._last_t is None:
                self._last, self._last_t = s, t
            elif s != self._last:
                dt = t - self._last_t      # `is None` guarded above, not falsiness
                if dt > 0:
                    self._rate = (s - self._last) / dt
                self._last, self._last_t = s, t
        # ONE exit, so the held value and the fresh one are compressed
        # identically — an early `return self._rate` on the no-telemetry path
        # emitted the RAW rate and made a decoded frame and a dropped one
        # disagree by two orders of magnitude
        return float(np.sign(self._rate) * np.log1p(abs(self._rate)))


class _GlideBase(Derived):
    """Shared glide-rate tracking with the measurement artifact masked out.

    A change of glide STATE makes `glide_speed` jump between 0 and its real
    value. That is the field becoming meaningful, not the character
    accelerating. Measured over 80,946 in-race ticks (2026-08-26):

        glide-state transition ticks   n=65      median |rate|  754.7
        steady-glide ticks             n=80,881  median |rate|    5.8

    0.1% of ticks, a median rate 130x the steady median, and 10 of the 20
    largest spikes in the whole dataset. Masked rather than compressed —
    compression makes a false reading smaller, it does not make it true.
    """
    def reset(self) -> None:
        self._last: float | None = None
        self._last_t: float | None = None
        self._gliding: bool | None = None
        self._rate = 0.0

    def _update(self, t: float, telem) -> None:
        s = _get(telem, "glide_speed")
        gl = _get(telem, "is_gliding")
        gl = None if gl is None else bool(gl)
        if s is None:
            return
        s = float(s)
        transition = self._gliding is not None and gl is not None and gl != self._gliding
        if self._last is None or self._last_t is None or transition:
            # re-seed across a transition so the NEXT tick differences two
            # comparable readings instead of one real and one meaningless
            self._last, self._last_t, self._gliding = s, t, gl
            if transition:
                self._rate = 0.0
            return
        if s != self._last:
            dt = t - self._last_t
            if dt > 0:
                self._rate = (s - self._last) / dt
            self._last, self._last_t = s, t
        self._gliding = gl


class GlideDecel(Derived):
    """How fast speed is being LOST, compressed: `log1p(max(0, -rate))`.

    Deceleration only, because that is the half that carries the signal the
    column was added for. The user's live report, 2026-08-26: *"hit terrain
    in mid section (correct decision is to move mouse down) and it reproduced
    correct behaviour"* — the impact response worked as soon as the ordering
    was right.

    Splitting off the acceleration half is what makes that usable. A single
    signed rate put the booster tail at +4.34 sigma, the largest input in the
    vector, and it propagated straight to the output: measured across the
    flights, commanded |yaw| in the 5 ticks after a speed spike was 3.09x and
    4.09x baseline for the signed-rate models against 0.51x and 0.66x for
    models without the column. The user saw it before it was measured —
    *"speed ramps cause amplitude jumps on mouse movements, but not always in
    correct directions"*.

    Positive (0 = not decelerating) so the network never has to learn that a
    sign flip changes the meaning of the axis.

        ordinary decay   -5.6 /s  ->  1.89
        p1 impact       -13.6 /s  ->  2.68
        hard impact     -86.8 /s  ->  4.47
    """
    def reset(self) -> None:
        _GlideBase.reset(self)

    _update = _GlideBase._update

    def read(self, t: float, det, telem) -> float:
        self._update(t, telem)
        return float(np.log1p(max(0.0, -self._rate)))


class Boost(Derived):
    """1.0 while speed is ramping UP hard — a discrete event, as a flag.

    A booster pickup or surge is not a magnitude the policy should scale its
    steering by; it is a thing that happened. Representing it as a rate is
    what produced the amplitude spikes above. As a flag it can inform
    without dominating, and it is exempt from z-scoring for the same reason
    every other flag is.

    The threshold is the measured p99 of the rate distribution (+14/s over
    80,946 in-race ticks) — the point past which a reading stops being glide
    dynamics, not a number chosen for effect. Glide-state transitions are
    masked upstream, so a takeoff cannot register as a boost.
    """
    continuous = False
    THRESHOLD = 14.0

    def reset(self) -> None:
        _GlideBase.reset(self)

    _update = _GlideBase._update

    def read(self, t: float, det, telem) -> float:
        self._update(t, telem)
        return 1.0 if self._rate > self.THRESHOLD else 0.0


class FacingFresh(Derived):
    """1.0 on a tick that carried a NEW facing reading, 0.0 on a held one.

    This is the companion `@facing_rate` needs. It was built on the premise
    that telemetry updates at ~20 Hz, so a repeat meant a stale reading. That
    premise is false (see `FacingRate`, measured 2026-09-10): a repeated
    heading is straight flight, not staleness. So this flag does not mark
    "remembered vs measured" - it marks "heading changed this tick vs did
    not", which on a straight segment is exactly the tick where the held
    `@facing_rate` is WRONG. Not in LIVE_BASELINE.

    It replaces an earlier `@facing_present` that meant "telemetry has ever
    produced a facing", which measured CONSTANT 1.0 over a whole episode
    (2026-08-26) — a dead input of exactly the kind `is_flying` and
    `telem_ok` turned out to be in v1. A flag that never varies is not a
    flag, and the cost of finding that out was one measurement.
    """
    continuous = False

    def reset(self) -> None:
        self._last: float | None = None

    def read(self, t: float, det, telem) -> float:
        facing = _get(telem, "facing")
        if facing is None:
            return 0.0                       # no reading at all is not fresh
        fresh = self._last is not None and float(facing) != self._last
        self._last = float(facing)
        return 1.0 if fresh else 0.0


#: Name -> factory. `@`-prefixed in a spec. A derived column is a class and
#: one entry here; a PLAIN path column is neither.
#:
#: The per-class entries are generated rather than listed, so a third ring
#: class would gain its whole set without touching this file.
DERIVED: dict[str, Callable[[], Derived]] = {
    "@facing_rate": FacingRate,
    "@facing_fresh": FacingFresh,
    "@glide_rate": GlideRate,
    "@glide_decel": GlideDecel,
    "@boost": Boost,
}
for _alias, _cls in CLASS_ALIAS.items():
    DERIVED[f"@{_alias}.age"] = (lambda c=_cls: SinceSeen(c))
    DERIVED[f"@{_alias}.log_age"] = (lambda c=_cls: LogSinceSeen(c))
    DERIVED[f"@{_alias}.last_size"] = (lambda c=_cls: LastSize(c))
    DERIVED[f"@{_alias}.seen"] = (lambda c=_cls: EverSeen(c))
    DERIVED[f"@{_alias}.last_u"] = (lambda c=_cls: LastUV(c, 0))
    DERIVED[f"@{_alias}.last_v"] = (lambda c=_cls: LastUV(c, 1))

#: Derived columns that take a numeric argument, named `@name.<value>`.
#: The argument belongs in the NAME so a window length is swept by editing a
#: spec — the same property that keeps plain columns out of this file. A
#: duration that lived here as a default would be exactly the kind of
#: unmeasured constant this generation exists to remove.
DERIVED_PARAM: dict[str, Callable[[float], Derived]] = {
    "@facing_delta": FacingDelta,
}
for _alias, _cls in CLASS_ALIAS.items():
    DERIVED_PARAM[f"@{_alias}.recency"] = (lambda tau, c=_cls: Recency(c, tau))


def make_derived(name: str) -> Derived:
    """Instantiate a derived column from its spec name.

    A parametrised column is `<name>:<value>` — `@facing_delta:0.50`,
    `@cur.recency:0.30`. The separator is a COLON, not a dot: the prefix may
    itself contain dots (`@cur.recency`) and so may the value (`0.50`), so
    splitting on a dot cannot tell the two apart. Exact names are matched
    first, so `@cur.age` can never be read as a parametrised column.
    """
    if name in DERIVED:
        return DERIVED[name]()
    head, sep, arg = name.partition(":")
    if sep and head in DERIVED_PARAM:
        try:
            return DERIVED_PARAM[head](float(arg))
        except ValueError as exc:
            raise ValueError(f"{name!r}: {head} needs a numeric argument "
                             f"(e.g. {head}:0.20), got {arg!r}") from exc
    raise ValueError(
        f"unknown derived column {name!r}; have {sorted(DERIVED)} "
        f"and parametrised {sorted(k + ':<value>' for k in DERIVED_PARAM)}")


# ---------------------------------------------------------------------------
# the spec
# ---------------------------------------------------------------------------
#: The starting vector for the perception_v2 generation: the two ring
#: positions with their presence flags, the telemetry that describes the
#: flight regime, and measured yaw rate. Eleven columns.
#:
#: What is deliberately absent, and why (user, 2026-08-26 pivot):
#:   age          v1 carried last-known-position + age so the policy could
#:                learn its own coast. v2 declines to answer far more often
#:                than v1, so `age` is a bigger, noisier column exactly when
#:                it is least trustworthy. `present` alone, no hold.
#:   confidence   under v2 this is the decision's own margin, not a
#:                detector's confidence. It is a real number but it is not
#:                the same number v1 called `conf`, so it starts out.
#:   extent       apparent size; a half-visible ring looks smaller without
#:                being farther. Measured null in v1 (scale/tau round).
#:   uv rate      screen velocity; v1 clipped it and pinned 19-24% of frames
#:                at the clip during ring switches. If it comes back it comes
#:                back as a rejection, not a clip.
#:   facing flag  a boolean "was this reading fresh" (user, 2026-08-26: no
#:                point). `@facing_fresh` stays in the registry, out of the
#:                default. The two facing columns kept are both real numbers:
#:                how fast the character is turning NOW, and how far it has
#:                net turned recently.
#:
#: The 0.50s window on `@facing_delta` is measured, not chosen freely
#: (2026-08-26, three episodes). Two properties move monotonically with
#: window length: correlation with `@facing_rate` falls (0.58 -> 0.55 ->
#: 0.40 at 0.35/0.50/1.00s, so a longer window says more that the rate does
#: not), and the fraction of frames where signed and absolute sums differ
#: materially rises (19-23% -> 25-30% -> 31-38%, so the signed-vs-absolute
#: distinction does more work). Neither has an interior optimum, so where to
#: stop is a judgement: past ~0.5s the column stops describing "what I just
#: did". It is one string to sweep.
MINIMAL: tuple[str, ...] = (
    "cur.uv.0", "cur.uv.1", "cur.present",
    "nxt.uv.0", "nxt.uv.1", "nxt.present",
    "telem.glide_speed", "telem.is_gliding", "telem.is_falling",
    "@facing_rate", "@facing_delta:0.50",
)

#: The columns v1's 23-d `facing` vector held, expressed in this module's
#: names, for a like-for-like control. `age` and `confidence` change meaning
#: under v2 (see `MINIMAL`), so this is the same SHAPE, not the same numbers.
LIKE_V1: tuple[str, ...] = (
    "cur.uv.0", "cur.uv.1", "cur.present", "cur.confidence", "cur.extent.0",
    "nxt.uv.0", "nxt.uv.1", "nxt.present", "nxt.confidence", "nxt.extent.0",
    "telem.glide_speed", "telem.is_gliding", "telem.is_falling",
    "@facing_rate", "@facing_fresh",
)


#: `MINIMAL` plus the ring-passage block (user, 2026-08-26).
#:
#: The hypothesis, in the user's words: "if last current ring was 1 ms ago,
#: and size was massive -> means we passed it". Age alone cannot say that and
#: size alone cannot either; the two together separate **flew through it**
#: from **lost track of it**, which is the ring-transition event the policy
#: has no other way to perceive. It is the timing signal `tau` was built for
#: and failed to deliver, needing one detection and a clock instead of two
#: clean consecutive size readings.
#:
#: `@cur.seen` is not optional decoration: `@cur.age` reads 0.0 both when the
#: ring is present and before the first detection of the race, and this is
#: what tells those apart.
WITH_PASSAGE: tuple[str, ...] = MINIMAL + (
    "@cur.log_age", "@cur.last_size", "@cur.seen",
)

#: The vector every surviving hybrid policy was trained on and flies with -
#: `g3_pass_split`, `g5_bigdata` and `g5_gen3clean` carry exactly these 18
#: names, in this order, in their checkpoint meta (checked 2026-09-10).
#:
#: `WITH_PASSAGE` plus two later additions that were never promoted to a
#: default:
#:
#:   - `@cur.recency:0.30`, `@nxt.recency:0.30` - graded presence, and the
#:     columns the `sliding` gate reads. ORDER MATTERS: they must sit at
#:     indices 14-15, where the checkpoints' `gate_cols` point.
#:   - `@glide_decel`, `@boost` - the impact-response fix. A single signed
#:     speed rate put booster spikes at +4.3 sigma and drove commanded yaw to
#:     3-4x baseline after each; split into deceleration and a boost flag, it
#:     informs without dominating.
#:
#: Named because it had no name: the baselines were trained from an explicit
#: 18-string `--columns` list, so the trainer's default stayed the 14-column
#: `WITH_PASSAGE` with the `any` gate - a configuration older than every model
#: worth comparing against. Training with the defaults silently changed the
#: features AND the gate at once.
LIVE_BASELINE: tuple[str, ...] = WITH_PASSAGE + (
    "@cur.recency:0.30", "@nxt.recency:0.30", "@glide_decel", "@boost",
)


@dataclass(frozen=True)
class FeatureSpec:
    """The feature vector, as a list of column names.

    `history > 1` stacks the last N rows oldest->newest, so the policy can
    derive screen velocity itself rather than being handed a hand-computed,
    hand-clipped rate.
    """
    columns: tuple[str, ...] = MINIMAL
    history: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "columns", tuple(self.columns))
        for c in self.columns:
            if c.startswith("@"):
                make_derived(c)          # raises with the available names
        if len(set(self.columns)) != len(self.columns):
            dupes = sorted({c for c in self.columns
                            if self.columns.count(c) > 1})
            raise ValueError(f"duplicate column(s) {dupes}")
        if self.history < 1:
            raise ValueError("history must be >= 1")

    @property
    def base_dim(self) -> int:
        return len(self.columns)

    @property
    def dim(self) -> int:
        return self.base_dim * self.history

    def continuous_mask(self) -> np.ndarray:
        """True where a column is a quantity to z-score, False for a flag."""
        return np.array([make_derived(c).continuous if c.startswith("@")
                         else not _flagged(c)
                         for c in self.columns], dtype=bool)

    def validate(self) -> list[str]:
        """Complaints about the spec that are not errors, only mistakes.

        The one that matters: a position without its presence flag. `uv`
        (0, 0) is dead screen centre, a perfectly ordinary place for a ring
        to be, so a policy given `cur.uv.*` and no `cur.present` cannot
        tell a centred ring from no ring at all.
        """
        out = []
        for alias in CLASS_ALIAS:
            has_uv = any(c.startswith(f"{alias}.uv") for c in self.columns)
            if has_uv and f"{alias}.present" not in self.columns:
                out.append(f"{alias}.uv.* without {alias}.present — the policy "
                           f"cannot tell a centred ring from a missing one")
        return out

    def to_dict(self) -> dict:
        return {"columns": list(self.columns), "history": self.history}

    @staticmethod
    def from_dict(d: dict) -> "FeatureSpec":
        return FeatureSpec(columns=tuple(d["columns"]),
                           history=int(d.get("history", 1)))


# ---------------------------------------------------------------------------
# building rows
# ---------------------------------------------------------------------------
class FeatureBuilder:
    """Incremental per-tick builder — one instance per episode, and the same
    code path offline and live so the two cannot drift."""

    def __init__(self, spec: FeatureSpec) -> None:
        self.spec = spec
        self._derived = {c: make_derived(c) for c in spec.columns if c.startswith("@")}
        self.reset()

    def reset(self) -> None:
        for d in self._derived.values():
            d.reset()

    def step(self, t: float, det: dict | None, telem) -> np.ndarray:
        """One tick -> (base_dim,) float32. `det` is a detections.jsonl row
        (or None for a tick with no perception output); `telem` is a
        `Telemetry`, a dict, or None."""
        row = [self._derived[c].read(t, det, telem) if c in self._derived
               else read_path(det, telem, c)
               for c in self.spec.columns]
        return np.array(row, dtype=np.float32)


def build_matrix(ts, dets, telems, spec: FeatureSpec) -> np.ndarray:
    """(n, base_dim) float32 for one episode, un-normalized.

    Takes three parallel sequences rather than a tick object so that a JSON
    dump, a recorded episode and a live buffer all feed it the same way.
    """
    ts, dets, telems = list(ts), list(dets), list(telems)
    if not (len(ts) == len(dets) == len(telems)):
        raise ValueError(f"{len(ts)} ts, {len(dets)} detections, {len(telems)} telem")
    b = FeatureBuilder(spec)
    if not ts:
        return np.zeros((0, spec.base_dim), dtype=np.float32)
    return np.stack([b.step(t, d, m) for t, d, m in zip(ts, dets, telems)])


def read_detection_rows(path: str | Path) -> dict[int, dict]:
    """`detections.jsonl` as `{seq: row}` — plain dicts, no schema import.

    Keyed by `seq`, never by position: `seq` is the capture counter and does
    not start at 0, so a positional join silently misaligns everything (the
    same bug that was in `scripts/perception/score.py`).

    **Hardened 2026-09-10** to match `training_gen5.read_detection_rows`, which
    the labeller's suggestions were meant to share and had drifted from:

    - `seq == -1` rows (failed telemetry decode) are DROPPED. Keyed naively,
      every one of them collapsed onto the key -1 and the last was handed to
      every sentinel tick - a wrong suggestion shown as a right one.
    - A repeated real `seq` RAISES. The 16-bit counter wraps, and on a long
      enough episode a value recurs; the old `out[seq] = r` let the later row
      silently win. `viewer.suggestions` catches the error and shows "no
      suggestions" for that episode, which is visible; a misaligned row is not.
    """
    out: dict[int, dict] = {}
    dupes: list[int] = []
    for line in Path(path).read_text().splitlines():
        if line.strip():
            r = json.loads(line)
            seq = int(r["seq"])
            if seq < 0:
                continue
            if seq in out:
                dupes.append(seq)
            out[seq] = r
    if dupes:
        raise ValueError(f"{path}: seq {sorted(set(dupes))[:6]} repeats - the "
                         f"counter wrapped inside this episode, so a seq-keyed "
                         f"lookup cannot be trusted here")
    return out


def align_to_ticks(ticks, rows: dict[int, dict]) -> list[dict | None]:
    """One detection row per tick, matched on `seq`; None where perception
    produced nothing for that tick. None is a legitimate row — every column
    then reads 0.0, and the `present` flags say why."""
    return [rows.get(int(getattr(t, "seq", -1))) for t in ticks]


def stack_history(mat: np.ndarray, idx: int, history: int) -> np.ndarray:
    """Rows [idx-history+1 .. idx] flattened oldest->newest; indices before
    the episode start clamp to row 0."""
    rows = [mat[max(0, idx - (history - 1 - j))] for j in range(history)]
    return np.concatenate(rows).astype(np.float32)


def normalize_stats(mats: list[np.ndarray], cont_mask: np.ndarray):
    """Column mean/std over all training ticks; flag columns get (0, 1) so
    normalization is a no-op there. Stored in checkpoint meta — live must
    apply the identical transform."""
    stacked = np.concatenate(mats, axis=0)
    mean = np.zeros(stacked.shape[1], dtype=np.float32)
    std = np.ones(stacked.shape[1], dtype=np.float32)
    mean[cont_mask] = stacked[:, cont_mask].mean(axis=0)
    std[cont_mask] = np.maximum(stacked[:, cont_mask].std(axis=0), 1e-6)
    return mean, std


def apply_normalization(mat: np.ndarray, mean, std) -> np.ndarray:
    return ((mat - np.asarray(mean)) / np.asarray(std)).astype(np.float32)
