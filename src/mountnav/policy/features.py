"""Per-tick feature vectors for the detection-conditioned policy (2026-08-23).

"Decisions driven by reliable data, not frame structure" (user, 2026-08-23):
these are the non-pixel inputs — detector outputs + telemetry — assembled
into one flat vector per tick, from the detection cache
(`scripts/cache_detections.py`) + the episode's own ticks.

Design rules from the input discussion (docs/devlog.md 2026-08-23):
- ring SIZE is excluded (half-visible ring looks smaller != actually
  farther — user's live verdict);
- every optional quantity travels with a presence flag — zeros are valid
  values (screen center), absence must be its own signal;
- the detection state is LAST-KNOWN + age, not present-or-nothing: D4's
  own philosophy ("age_ms is an input to the policy") finally implemented
  at the policy level — the network can learn its own coast/decay;
- absolute position/facing/race_time never enter (course-memorization
  poison); commanded-action history never enters (inertia trap).

Fusion mirrors the live FallbackDetector: YOLO's best box above
`yolo_conf` wins; else the trained head's detection; else nothing.

`history > 1` stacks the last N base vectors (oldest -> newest) so the
network can derive target screen velocity itself — which is why
`use_uv_rate` (the hand-computed one-step rate) is a separate, sweepable
axis rather than always-on.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from mountnav.perception.boxes import (
    DEFAULT_IOS_THRESHOLD, DEFAULT_MAX_AREA_RATIO, dedupe_boxes,
)
from mountnav.perception.coherence import CoherenceConfig, enforce
#: How long a held facing rate stays valid before the character is
#: treated as genuinely not turning (~5 telemetry periods at ~20Hz).
_FACING_HOLD_S = 0.25

from mountnav.schemas import Tick
from mountnav.viewer.labels_io import CLASSES, CURRENT, NEXT


@dataclass(frozen=True)
class FeatureConfig:
    yolo_conf: float = 0.25     # fusion threshold, matches live YoloRingDetector default
    use_conf: bool = True       # confidence of the last fused detection
    # Hand-computed one-step screen velocity (du, dv, rate_present). Default
    # ON since 2026-08-24: measured on run22 it is the single largest input
    # win found - rmse 0.790 -> 0.775 overall, and better on every detection
    # slice. It is also the only feature that says which way the ring was
    # travelling, so it is what the policy has to work with when detection
    # drops: on no-detection frames it lifts the amplitude ratio 0.34 -> 0.43
    # (it keeps steering instead of freezing) while RMSE there gets *worse*,
    # because a human who has lost the ring does something idiosyncratic that
    # per-tick error punishes you for not copying.
    use_uv_rate: bool = True
    topk: int = 0               # 0 = off; else K YOLO box slots (u, v, conf, present)
    use_source: bool = False    # one-hot: last fused detection came from yolo / head
    use_telemetry: bool = True  # glide_speed + regime flags + telem-ok flag
    # Drop the two telemetry columns measured to carry no information
    # (2026-08-25): `is_flying` is identical to `is_gliding` on 100.0% of
    # frames, and `telem_ok` is constant because decoding never failed. Kept
    # as a flag rather than deleted because `telem_ok` is the ONLY signal
    # separating "telemetry decode failed" (all-zero row) from "not gliding",
    # so dropping it trades a dead input for an ambiguity that has not bitten
    # yet. `is_falling` stays: rare (0.57%) but it is the terrain signal.
    lean_telemetry: bool = False
    # Measured yaw rate from telemetry `facing` (2026-08-25). NOT absolute
    # facing - that is the course-memorisation poison this module's docstring
    # excludes. The DELTA is proprioception: the policy is otherwise fully
    # open-loop on its own actions, emitting a yaw rate and never learning
    # whether the character actually turned. It cannot perceive hitting a
    # wall, sliding, or turn radius changing with speed - all states where
    # commanded and actual yaw diverge ("slided on walls, lost a lot of
    # speed", user, eval_r40). Two columns: rate and a present flag.
    use_facing_rate: bool = False
    # Consensus fusion (2026-08-25). `fuse_detection` is a FALLBACK: best YOLO
    # box wins, the head is consulted only when YOLO found nothing. That is
    # wrong in two measured ways. (1) The head's confidence is capped at 0.599
    # by construction (`target_visible_p = sigmoid(10*(score - 0.96))` with
    # score in [0.96, 1]), while YOLO's median is 0.895 - so the head loses
    # every comparison that uses confidence, which is also why
    # `coherence_select="conf"` measured WORSE than off. (2) The head is not a
    # last resort: measured over run21-25, both detectors fire on 56% of
    # class-slots and the head is the ONLY source on 25% of them.
    #
    # Consensus instead treats them as two independent observers and derives a
    # CALIBRATED confidence from whether they agree, which needs no trustworthy
    # per-detector number. It also lets one detector correct the other's class:
    # a YOLO box labelled `current` that sits on `head_next` and not on
    # `head_current` is evidence the box is the next ring.
    use_consensus: bool = False
    # Distance below which two detectors are describing the same object.
    # Measured on run21-25: at 0.08 the same class agrees 79.6% of the time
    # while different classes land within it only 17.4% - a 4.6:1 separation.
    # (Same-class p50 is 0.031; cross-class p50 is 0.218.)
    agree_uv: float = 0.08
    # Apparent-size block (2026-08-25). Ring SIZE itself is excluded from this
    # module by design - a half-visible ring looks smaller without being
    # farther - and that objection is fatal to `scale` alone. It is NOT fatal
    # to the time-to-contact `tau = scale / (d scale/dt)`: a ring clipped to a
    # constant fraction of visibility scales numerator and denominator by the
    # same factor, so tau is invariant to a steady visibility bias. Tau is
    # also the quantity the timing failures need - when to stop turning and
    # commit through the gate - which absolute distance is not.
    #
    # Four columns per stream: scale, its RELATIVE rate, tau, present. The
    # rate is relative (per-second fraction of current size) rather than
    # absolute for the same invariance reason, and tau is its reciprocal.
    use_scale: bool = False
    scale_rate_clip: float = 3.0    # |relative growth|/s cap for the stored rate
    tau_clip: float = 5.0           # seconds; tau saturates rather than diverging at g~0
    # Above this relative rate a reading is not motion, it is the detector
    # switching rings. `uv_rate` clips such jumps, which converts nonsense
    # into a CONFIDENT maximal reading (measured: du/dv pinned at rate_clip on
    # 19-24% of frames). Here they are rejected instead - hold the last value
    # and drop the present flag, the same zero-order hold `facing_rate` uses.
    scale_implausible: float = 8.0
    history: int = 1            # base vectors stacked per sample (1 = current tick only)
    age_cap_s: float = 2.0
    rate_clip: float = 5.0      # uv units/s, |clip| — one noisy jump must not dominate
    # Nested-box de-duplication (mountnav.perception.boxes): NMS suppresses
    # by IoU, which cannot remove a box contained inside a larger one, so
    # one ring can arrive as 2-3 stacked boxes. 0 disables. Requires a
    # cache with box extents (cache_detections.py v2); rows without extents
    # pass through untouched.
    dedupe_ios: float = DEFAULT_IOS_THRESHOLD
    dedupe_mode: str = "best"   # "best" (keep top conf) | "union" (bounding box)
    # refuse merges between wildly different box sizes: a distant ring seen
    # *through* a near one is contained in it without being a duplicate
    dedupe_max_area_ratio: float = DEFAULT_MAX_AREA_RATIO
    # Two-class detection (cache v3): give `current` and `next` their own
    # detection blocks instead of pooling them. Pooled, a next ring competes
    # with the current one for the same slot - which is the multi-ring
    # failure the two-class split exists to remove, reintroduced at the
    # policy input. Requires a cache whose boxes carry a class.
    per_class: bool = False
    # Frame-level coherence (mountnav.perception.coherence): cull the
    # class assignments a single frame cannot all be true about - two
    # `current` rings, or a `next` box on the same ring as a `current` one.
    # `""` disables; otherwise it names the selector that picks the one
    # surviving `current`.
    #
    # Measured over all 356 labelled both-ring frames, deployed detector:
    # the wrong ring was steered at on 28% of them raw, 17% with `area`.
    # `conf` is *worse than off* (30%) - detector confidence is
    # anti-correlated with which ring to fly at. Runs before the class
    # filter, because the whole point is that it is cross-class.
    coherence_select: str = "area"
    # Bias the `current` selection toward the ring chosen last tick - see
    # `CoherenceConfig.stickiness`. 0 disables (default), so enabling it is a
    # deliberate, sweepable choice rather than a silent behaviour change to
    # every policy trained before it.
    #
    # Measured on run22 and a live flight: among frames whose top two
    # `current` candidates are within 25% area, `area` selection jumps ring
    # on 26-31% of frames. At 0.25 that falls to 4-10% while the overall jump
    # rate also drops slightly, so it is not trading one for the other.
    coherence_stickiness: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "FeatureConfig":
        return FeatureConfig(**d)


def _detection_block_dim(cfg: FeatureConfig) -> int:
    """Columns describing one detection stream (one ring class, or the
    single pooled stream when `per_class` is off)."""
    dim = 4                                  # u_last, v_last, fresh, age_s
    dim += 1 if cfg.use_conf else 0
    dim += 3 if cfg.use_uv_rate else 0       # du, dv, rate_present
    dim += 1 if cfg.use_consensus else 0     # detectors agree on this class
    dim += 4 if cfg.use_scale else 0         # scale, scale_rate, tau, scale_present
    dim += 4 * cfg.topk                      # per slot: u, v, conf, present
    dim += 2 if cfg.use_source else 0        # is_yolo, is_head
    return dim


def base_dim(cfg: FeatureConfig) -> int:
    blocks = len(CLASSES) if cfg.per_class else 1
    dim = blocks * _detection_block_dim(cfg)
    if cfg.use_telemetry:                    # glide/100, gliding, flying, falling, telem_ok
        dim += 3 if cfg.lean_telemetry else 5
    dim += 2 if cfg.use_facing_rate else 0   # measured yaw rate, present flag
    return dim


def feature_dim(cfg: FeatureConfig) -> int:
    return base_dim(cfg) * cfg.history


def stream_columns(cfg: FeatureConfig) -> list[tuple[str | None, int]]:
    """`(ring class, first column)` for each detection stream in a base
    feature row.

    The first two columns of a stream are the `u, v` the policy is actually
    steering from, and the third is its `fresh` flag - so this is what lets a
    viewer draw the position that entered the decision rather than
    re-deriving it from the cache and hoping the two agree. `None` is the
    pooled stream (`per_class` off), which carries no class."""
    block = _detection_block_dim(cfg)
    classes: list[str | None] = list(CLASSES) if cfg.per_class else [None]
    return [(cls, i * block) for i, cls in enumerate(classes)]


def column_names(cfg: FeatureConfig) -> list[str]:
    """Name of every column in a base feature row, in order.

    The single source of truth for which index means what — used by the
    `--drop-cols` ablation to resolve names, and by any analysis that reports
    per-column numbers. Hand-written column maps drift; this one is built from
    the same config that builds the row, so it cannot.

    Names are `<stream>.<field>`, where the stream is the ring class
    (`cur`/`nxt`) or `det` for the pooled single-stream layout.
    """
    short = {CURRENT: "cur", NEXT: "nxt", None: "det"}
    names: list[str] = []
    for cls, _offset in stream_columns(cfg):
        s = short[cls]
        names += [f"{s}.u", f"{s}.v", f"{s}.fresh", f"{s}.age"]
        if cfg.use_conf:
            names.append(f"{s}.conf")
        if cfg.use_uv_rate:
            names += [f"{s}.du", f"{s}.dv", f"{s}.rate_p"]
        if cfg.use_consensus:
            names.append(f"{s}.agree")
        if cfg.use_scale:
            names += [f"{s}.scale", f"{s}.scale_rate", f"{s}.tau", f"{s}.scale_p"]
        for k in range(cfg.topk):
            names += [f"{s}.top{k}.u", f"{s}.top{k}.v", f"{s}.top{k}.conf", f"{s}.top{k}.present"]
        if cfg.use_source:
            names += [f"{s}.is_yolo", f"{s}.is_head"]
    if cfg.use_telemetry:
        names += ["glide_spd", "is_gliding", "is_falling"] if cfg.lean_telemetry else \
                 ["glide_spd", "is_gliding", "is_flying", "is_falling", "telem_ok"]
    if cfg.use_facing_rate:
        names += ["facing_rate", "facing_present"]
    return names


def resolve_columns(cfg: FeatureConfig, patterns: list[str]) -> list[int]:
    """Column indices named by `patterns`, which may be exact names or
    `prefix.*` wildcards (`nxt.*` = the whole `next` detection block).

    Raises on a pattern that matches nothing — a silently-ignored ablation
    flag would produce a run that looks like the ablation and is the control.
    """
    names = column_names(cfg)
    hit: set[int] = set()
    for p in patterns:
        if p.endswith(".*"):
            pref = p[:-1]                          # keep the dot
            matched = [i for i, n in enumerate(names) if n.startswith(pref)]
        else:
            matched = [i for i, n in enumerate(names) if n == p]
        if not matched:
            raise ValueError(f"--drop-cols {p!r} matches no column; available: {names}")
        hit.update(matched)
    return sorted(hit)


#: Detector class name -> label class, for reading cache v3 rows.
_BOX_CLASS = {"ring_current": CURRENT, "ring_next": NEXT, CURRENT: CURRENT, NEXT: NEXT}


def box_class(box) -> str | None:
    """The label class of a cached box, or None for a class-less (v2) box."""
    return _BOX_CLASS.get(box[5]) if len(box) > 5 else None


def candidate_boxes(cache_row: dict, yolo_conf: float, dedupe_ios: float = 0.0,
                    dedupe_mode: str = "best",
                    max_area_ratio: float = DEFAULT_MAX_AREA_RATIO,
                    cls: str | None = None,
                    coherence_select: str = "",
                    coherence_stickiness: float = 0.0,
                    previous_uv: tuple[float, float] | None = None) -> list:
    """YOLO boxes above `yolo_conf`, best-confidence first, optionally
    de-duplicated and made frame-coherent.

    De-duplication needs box extents, which only a v2 detection cache
    carries (`scripts/cache_detections.py`); rows written by the v1 format
    are 3-tuples and pass through untouched, so an old cache still trains
    (just without the nested-box fix).

    The coherence pass runs **before** the `cls` filter and after the
    confidence filter. Before, because it is cross-class by nature - it
    decides which of two `current` boxes is really the current ring and
    relabels the other `next`, which cannot be done once one class has been
    filtered away. After, because a box below the fusion threshold is not a
    candidate for anything and should not be able to win an arbitration."""
    boxes = [b for b in cache_row.get("yolo", []) if b[2] >= yolo_conf]
    if coherence_select and all(len(b) >= 6 for b in boxes):
        boxes = [list(b) for b in enforce(
            [tuple(b[:6]) for b in boxes],
            CoherenceConfig(select_by=coherence_select,
                            stickiness=coherence_stickiness),
            previous_uv=previous_uv)]
    if cls is not None:
        # a class-less box (v2 cache) belongs to `current` by definition -
        # that is what the single-class detector was trained to find
        boxes = [b for b in boxes if (box_class(b) or CURRENT) == cls]
    if dedupe_ios > 0 and all(len(b) >= 5 for b in boxes):
        # [:6] not [:5] - a cached class name (two-class weights) has to reach
        # `dedupe_boxes`, or cross-class merging silently comes back
        boxes = dedupe_boxes([tuple(b[:6]) for b in boxes], dedupe_ios, dedupe_mode,
                             max_area_ratio)
    return sorted(boxes, key=lambda b: -b[2])


def head_slot(cache_row: dict, cls: str | None) -> list | None:
    """This class's head detection. Cache v3 writes `head_current`/
    `head_next`; v2 wrote a single `head`, which is the current-ring head by
    definition, so a v2 row answers for `current` and has nothing for
    `next`."""
    if cls is None:
        return cache_row.get("head")
    if f"head_{cls}" in cache_row:
        return cache_row[f"head_{cls}"]
    return cache_row.get("head") if cls == CURRENT else None


def fuse_detection(cache_row: dict, yolo_conf: float, dedupe_ios: float = 0.0,
                   dedupe_mode: str = "best",
                   max_area_ratio: float = DEFAULT_MAX_AREA_RATIO,
                   cls: str | None = None
                   ) -> tuple[tuple[float, float], float, str] | None:
    """(uv, conf, source) of the fused detection for one frame, or None.
    Mirrors FallbackDetector: best YOLO box above threshold, else head.
    `cls` restricts both to one ring class."""
    boxes = candidate_boxes(cache_row, yolo_conf, dedupe_ios, dedupe_mode,
                            max_area_ratio, cls)
    if boxes:
        return (boxes[0][0], boxes[0][1]), boxes[0][2], "yolo"
    head = head_slot(cache_row, cls)
    if head is not None:
        return (head[0], head[1]), head[2], "head"
    return None


#: Calibrated confidence per consensus outcome. These replace the raw
#: detector confidence, which is not comparable between the two: YOLO's
#: median is 0.895 while the head is capped at 0.599 by construction, so the
#: raw number encodes WHICH detector fired more than how sure it is.
CONSENSUS_CONF = {
    "agree": 1.00,      # both detectors, same class, within agree_uv
    "yolo": 0.70,       # YOLO only
    "head": 0.60,       # head only - 25% of class-slots, not a rare fallback
    "conflict": 0.30,   # both fired for this class but far apart
}


def fuse_consensus(cache_row: dict, boxes: list, cls: str | None,
                   cfg: FeatureConfig
                   ) -> tuple[tuple[float, float], float, str, float] | None:
    """`(uv, calibrated_conf, source, agree)` for one class, or None.

    Two independent observers rather than a preference order:

    1. **Agree** - both fire for this class within `agree_uv`. Highest
       confidence, and the position taken from YOLO because a box centre
       carries extents the head does not.
    2. **Class correction** - both fire but far apart, AND the YOLO box sits
       closer to the OTHER class's head than to this one's. That is evidence
       YOLO mislabelled the ring, so this class uses its own head detection
       instead of the box. This is the case a fallback can never handle: the
       box is present and confident, and simply belongs to the other stream.
    3. **Conflict** - both fire, far apart, no cross-class evidence either
       way. Keep YOLO's position but mark the confidence down; the caller
       still sees `agree=0`.
    4. **Single source** - whichever fired.

    `boxes` is the already-filtered, coherence-resolved candidate list for
    `cls`, so this function never re-does class arbitration among boxes - it
    only arbitrates BETWEEN detectors.
    """
    other = NEXT if cls == CURRENT else CURRENT
    y = (float(boxes[0][0]), float(boxes[0][1])) if boxes else None
    yconf = float(boxes[0][2]) if boxes else 0.0
    hs = head_slot(cache_row, cls)
    h = (float(hs[0]), float(hs[1])) if hs else None
    hos = head_slot(cache_row, other) if cls is not None else None
    ho = (float(hos[0]), float(hos[1])) if hos else None

    if y is None and h is None:
        return None
    if y is None:
        return h, CONSENSUS_CONF["head"], "head", 0.0
    if h is None:
        return y, CONSENSUS_CONF["yolo"], "yolo", 0.0

    d_same = float(np.hypot(y[0] - h[0], y[1] - h[1]))
    if d_same <= cfg.agree_uv:
        return y, CONSENSUS_CONF["agree"], "agree", 1.0

    if ho is not None:
        d_cross = float(np.hypot(y[0] - ho[0], y[1] - ho[1]))
        if d_cross < d_same:
            # the box is sitting on the other class's ring - believe the head
            return h, CONSENSUS_CONF["head"], "head_corrected", 0.0

    return y, CONSENSUS_CONF["conflict"], "conflict", 0.0


class _StreamState:
    """Per-detection-stream memory: last-known target, when it was last seen,
    and its screen velocity."""

    def __init__(self) -> None:
        self.last_uv = (0.0, 0.0)
        self.last_conf = 0.0
        self.last_source: str | None = None
        self.last_t: float | None = None
        self.prev_det: tuple[tuple[float, float], float] | None = None
        self.rate = (0.0, 0.0)
        self.rate_present = 0.0
        self.last_scale = 0.0
        self.prev_scale: tuple[float, float] | None = None   # (scale, t)
        self.scale_rate = 0.0
        self.tau = 0.0
        self.scale_present = 0.0


class FeatureState:
    """Incremental per-tick feature builder — the single implementation
    shared by offline training (`build_base_matrix` below) and the live
    loop (`mountnav.policy.live`), so train/live vectors are computed by
    the same code path, not two parallel copies."""

    def __init__(self, cfg: FeatureConfig) -> None:
        self.cfg = cfg
        # one independent tracker per detection stream: last-known position,
        # age and screen velocity are per-class quantities, and sharing them
        # would let a `next` sighting reset the `current` ring's age
        self._streams = {cls: _StreamState() for cls in
                         (CLASSES if cfg.per_class else (None,))}
        self._last_facing: float | None = None
        self._last_facing_t: float | None = None
        self._facing_rate = 0.0
        self._facing_present = 0.0

    def step(self, t: float, telem, cache_row: dict) -> np.ndarray:
        """One tick: t = capture timestamp, telem = Telemetry | None,
        cache_row as written by scripts/cache_detections.py (v2) or
        scripts/hybrid/cache_detections.py (v3). Returns the (base_dim,)
        float32 vector, un-normalized."""
        cfg = self.cfg
        cols: list[float] = []
        for cls, stream in self._streams.items():
            cols.extend(self._detection_block(t, cache_row, cls, stream))
        if cfg.use_telemetry:
            if telem is None:
                cols.extend([0.0, 0.0, 0.0] if cfg.lean_telemetry
                            else [0.0, 0.0, 0.0, 0.0, 0.0])
            else:
                if cfg.lean_telemetry:
                    cols.extend([telem.glide_speed / 100.0, float(telem.is_gliding),
                                 float(telem.is_falling)])
                else:
                    cols.extend([telem.glide_speed / 100.0, float(telem.is_gliding),
                                 float(telem.is_flying), float(telem.is_falling), 1.0])
        if cfg.use_facing_rate:
            # Telemetry `facing` updates at ~20Hz while capture runs at 40-53Hz,
            # so >54% of ticks carry an UNCHANGED value (measured 2026-08-25).
            # Differencing every tick emits rate=0 on those, asserting "the
            # character did not turn" when the truth is "no fresh reading".
            # Instead recompute only when the value moves and zero-order-hold
            # between updates - which is what the character is actually doing.
            if telem is not None:
                if self._last_facing is None:
                    self._last_facing, self._last_facing_t = telem.facing, t
                elif telem.facing != self._last_facing:
                    dt = t - self._last_facing_t
                    if 0.0 < dt < 0.5:
                        # shortest signed arc: facing wraps at 360, so a turn
                        # through north must not read as a 359-degree spin
                        d = (telem.facing - self._last_facing + 180.0) % 360.0 - 180.0
                        self._facing_rate = float(np.clip(
                            d / dt / 180.0, -cfg.rate_clip, cfg.rate_clip))
                    else:
                        self._facing_rate = 0.0
                    self._facing_present = 1.0
                    self._last_facing, self._last_facing_t = telem.facing, t
                elif (self._last_facing_t is not None
                      and t - self._last_facing_t > _FACING_HOLD_S):
                    self._facing_rate = 0.0      # settled: genuinely not turning
            else:
                self._facing_rate, self._facing_present = 0.0, 0.0
            cols.extend([self._facing_rate, self._facing_present])
        return np.array(cols, dtype=np.float32)

    @staticmethod
    def _fused_scale(boxes: list, head, cfg: FeatureConfig) -> float | None:
        """Apparent size of the detection that WON fusion, mirroring
        `fuse_detection`'s precedence: best YOLO box, else the head slot.

        sqrt(w*h) rather than the area itself, so the number is a length and
        its relative rate is the reciprocal of a time - which is what makes
        `tau` a time-to-contact in seconds."""
        if boxes:
            b = boxes[0]
            if len(b) > 4:
                w, h = max(float(b[3]), 0.0), max(float(b[4]), 0.0)
                return float(np.sqrt(w * h)) if w > 0 and h > 0 else None
            return None
        if head is not None and len(head) > 3:
            sc = float(head[3])
            return sc if sc > 0 else None
        return None

    def _update_scale(self, t: float, st: "_StreamState", boxes: list, head,
                      cfg: FeatureConfig) -> None:
        """Relative growth rate and time-to-contact for one stream.

        The rate is RELATIVE - a fraction of current size per second - so a
        ring seen at a constant fraction of its true extent (clipped by the
        screen edge, or occluded) yields the same number as a fully visible
        one. `tau = 1/g` inherits that invariance, which is the whole reason
        this block can exist when raw size is excluded.

        An implausible jump is REJECTED, not clipped: that reading is the
        detector changing rings, and clipping would turn it into a confident
        maximal closing rate at exactly the multi-ring moments that already
        cause trouble."""
        scale = self._fused_scale(boxes, head, cfg)
        if scale is None or scale <= 0.0:
            return
        if st.prev_scale is not None:
            ps, pt = st.prev_scale
            dt = t - pt
            if dt > 0.0 and ps > 1e-6:
                g = (scale - ps) / dt / ps
                if abs(g) <= cfg.scale_implausible:
                    st.scale_rate = float(np.clip(g, -cfg.scale_rate_clip,
                                                  cfg.scale_rate_clip))
                    st.tau = float(np.clip(1.0 / g, -cfg.tau_clip, cfg.tau_clip)) \
                        if g != 0.0 else cfg.tau_clip
                    st.scale_present = 1.0
                else:
                    # ring switch: keep the last believable rate, say so
                    st.scale_present = 0.0
        st.prev_scale = (scale, t)
        st.last_scale = scale

    def _detection_block(self, t: float, cache_row: dict, cls: str | None,
                         st: "_StreamState") -> list[float]:
        cfg = self.cfg
        # de-duplicated once per tick, then shared by fusion and the top-k
        # slots, so both see the same candidate set
        # Hysteresis anchors on the CURRENT stream's last position whichever
        # block is being built: coherence is cross-class and decides which
        # ring is `current`, so the `next` block must not anchor it on the
        # next ring's history - that would make the two blocks disagree about
        # which ring won.
        cur_stream = self._streams.get(CURRENT) or self._streams.get(None)
        previous_uv = (cur_stream.last_uv
                       if cur_stream is not None and cur_stream.last_t is not None
                       else None)
        boxes = candidate_boxes(cache_row, cfg.yolo_conf, cfg.dedupe_ios, cfg.dedupe_mode,
                                cfg.dedupe_max_area_ratio, cls, cfg.coherence_select,
                                cfg.coherence_stickiness, previous_uv)
        head = head_slot(cache_row, cls)
        agree = 0.0
        if cfg.use_consensus:
            con = fuse_consensus(cache_row, boxes, cls, cfg)
            fused = None if con is None else (con[0], con[1], con[2])
            agree = 0.0 if con is None else con[3]
        else:
            fused = fuse_detection({"yolo": boxes, "head": head}, cfg.yolo_conf)
        fresh = 0.0
        if fused is not None:
            uv, conf, source = fused
            if st.prev_det is not None:
                dt = t - st.prev_det[1]
                if dt > 0:
                    st.rate = (float(np.clip((uv[0] - st.prev_det[0][0]) / dt,
                                             -cfg.rate_clip, cfg.rate_clip)),
                               float(np.clip((uv[1] - st.prev_det[0][1]) / dt,
                                             -cfg.rate_clip, cfg.rate_clip)))
                    st.rate_present = 1.0
            if cfg.use_scale:
                self._update_scale(t, st, boxes, head, cfg)
            st.prev_det = (uv, t)
            st.last_uv, st.last_conf, st.last_source = uv, conf, source
            st.last_t = t
            fresh = 1.0
        age = cfg.age_cap_s if st.last_t is None else min(t - st.last_t, cfg.age_cap_s)

        cols: list[float] = [st.last_uv[0], st.last_uv[1], fresh, age]
        if cfg.use_conf:
            cols.append(st.last_conf)
        if cfg.use_uv_rate:
            cols.extend([st.rate[0], st.rate[1], st.rate_present])
        if cfg.use_consensus:
            # agreement of THIS tick, not the last-known one: it describes the
            # observation, and a stale agreement would assert corroboration
            # that no longer exists
            cols.append(agree)
        if cfg.use_scale:
            cols.extend([st.last_scale, st.scale_rate, st.tau, st.scale_present])
        if cfg.topk:
            slots = boxes[:cfg.topk]
            for k in range(cfg.topk):
                if k < len(slots):
                    cols.extend([slots[k][0], slots[k][1], slots[k][2], 1.0])
                else:
                    cols.extend([0.0, 0.0, 0.0, 0.0])
        if cfg.use_source:
            cols.extend([1.0 if st.last_source == "yolo" else 0.0,
                         1.0 if st.last_source == "head" else 0.0])
        return cols


def build_base_matrix(ticks: list[Tick], cache_rows: list[dict],
                      cfg: FeatureConfig) -> tuple[np.ndarray, np.ndarray]:
    """(n_ticks, base_dim) float32 matrix + boolean continuous-column mask
    (True = z-score this column at training time; flags stay 0/1)."""
    if len(ticks) != len(cache_rows):
        raise ValueError(f"{len(ticks)} ticks vs {len(cache_rows)} cache rows")
    state = FeatureState(cfg)
    mat = np.stack([state.step(tick.t_tick, tick.telem, row)
                    for tick, row in zip(ticks, cache_rows)]) if ticks else \
        np.zeros((0, base_dim(cfg)), dtype=np.float32)
    return mat.astype(np.float32), _continuous_mask(cfg)


def _continuous_mask(cfg: FeatureConfig) -> np.ndarray:
    mask: list[bool] = []
    for _ in range(len(CLASSES) if cfg.per_class else 1):
        mask.extend([True, True, False, True])            # u, v, fresh(flag), age
        if cfg.use_conf:
            mask.append(True)
        if cfg.use_uv_rate:
            mask.extend([True, True, False])
        if cfg.use_consensus:
            mask.append(False)                       # agreement is a flag
        if cfg.use_scale:
            mask.extend([True, True, True, False])   # scale, rate, tau, present
        for _k in range(cfg.topk):
            mask.extend([True, True, True, False])
        if cfg.use_source:
            mask.extend([False, False])
    if cfg.use_telemetry:
        mask.extend([True, False, False] if cfg.lean_telemetry
                    else [True, False, False, False, False])
    if cfg.use_facing_rate:
        mask.extend([True, False])
    return np.array(mask, dtype=bool)


def stack_history(mat: np.ndarray, frame_idx: int, history: int) -> np.ndarray:
    """Rows [frame_idx-history+1 .. frame_idx] flattened oldest->newest;
    indices before the episode start clamp to row 0."""
    rows = [mat[max(0, frame_idx - (history - 1 - j))] for j in range(history)]
    return np.concatenate(rows).astype(np.float32)


def normalize_stats(train_mats: list[np.ndarray], cont_mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Column mean/std over all train ticks; flag columns get (0, 1) so
    normalization is a no-op there. Stored in checkpoint meta — live must
    apply the identical transform."""
    stacked = np.concatenate(train_mats, axis=0)
    mean = np.zeros(stacked.shape[1], dtype=np.float32)
    std = np.ones(stacked.shape[1], dtype=np.float32)
    mean[cont_mask] = stacked[:, cont_mask].mean(axis=0)
    std[cont_mask] = np.maximum(stacked[:, cont_mask].std(axis=0), 1e-6)
    return mean, std


def apply_normalization(mat: np.ndarray, mean: np.ndarray, std: np.ndarray) -> np.ndarray:
    return ((mat - mean) / std).astype(np.float32)
