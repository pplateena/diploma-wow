# Фрагменти вихідного тексту комп'ютерної програми

«Програмна система візуально керованої навігації автономного агента
в динамічному середовищі з перешкодами»

Наведено парами «модуль — код». Коментарі, рядки документування та порожні
рядки вилучено; залишено лише виконуваний код.


## `addon/MountNavTelemetry/fields.lua`

Таблиця полів телеметричної смуги — єдине джерело істини для розкладки

```lua
MountNavLayout = {
    block_px   = 8,
    cal_blocks = 16,
    magic      = { 15, 0, 15 },
}
MountNavFields = {
    { name = "seq",          bits = 16, scale = 1,           offset = 0 },
    { name = "x",            bits = 24, scale = 0.01,        offset = -83886.08 },-- yd, biased to unsigned
    { name = "y",            bits = 24, scale = 0.01,        offset = -83886.08 },
    { name = "facing",       bits = 16, scale = 360 / 65536, offset = 0 },
    { name = "glide_speed",  bits = 12, scale = 0.05,        offset = -20 },
    { name = "ground_speed", bits = 12, scale = 0.05,        offset = 0 },
    { name = "charges",      bits = 8,  kind = "charges" },
    { name = "flags",        bits = 8,  kind = "flags",
      flags = { "is_gliding", "can_glide", "is_flying", "is_falling", "in_race",
                "race_starting", "spare2", "spare3" } },
    { name = "race_time",    bits = 16, scale = 0.01,        offset = 0 },
    { name = "ring_index",   bits = 8,  scale = 1,           offset = 0 },
    { name = "game_time",    bits = 32, scale = 0.001,       offset = 0 },
}
```

## `addon/MountNavTelemetry/strip.lua` (рядки 157–206)

Зчитування стану агента у середовищі

```lua
local function ReadTelemetry()
    seq = (seq + 1) % 65536
    local py, px = UnitPosition("player")
    px = Desecret("x", px, 0)
    py = Desecret("y", py, 0)
    local facingRad = Desecret("facing_rad", GetPlayerFacing(), nil)
    local facing = facingRad and (360 - math.deg(facingRad)) % 360 or 0
    local isGliding, canGlide, forwardSpeed = false, false, 0
    if C_PlayerInfo and C_PlayerInfo.GetGlidingInfo then
        isGliding, canGlide, forwardSpeed = C_PlayerInfo.GetGlidingInfo()
    end
    forwardSpeed = Desecret("glide_speed", forwardSpeed, 0)
    local groundSpeed = Desecret("ground_speed", GetUnitSpeed("player"), 0)
    local charges, chargeFrac = ReadCharges()
    local raceStarting, inRace = ReadRaceState()
    local raceTime = ReadRaceTime(inRace)
    return {
        seq          = seq,
        x            = px or 0,
        y            = py or 0,
        facing       = facing,
        glide_speed  = forwardSpeed or 0,
        ground_speed = groundSpeed or 0,
        charges      = charges,
        charge_frac  = chargeFrac,
        is_gliding   = isGliding or false,
        can_glide    = canGlide or false,
        is_flying    = IsFlying() or false,
        is_falling   = IsFalling() or false,
        in_race       = inRace,
        race_starting = raceStarting,
        race_time     = raceTime,
        ring_index    = 0,
        game_time     = GetTime(),
    }
end
```

## `addon/MountNavTelemetry/strip.lua` (рядки 209–245)

Квантування та побітове пакування у нібли

```lua
local function Quantize(value, bits, scale, offset)
    local q = math.floor((value - offset) / scale + 0.5)
    local maxv = 2 ^ bits - 1
    if q < 0 then q = 0 elseif q > maxv then q = maxv end
    return q
end
local nibbles = {}
local function PushBits(value, bits)
    for shift = bits - 4, 0, -4 do
        nibbles[#nibbles + 1] = math.floor(value / 2 ^ shift) % 16
    end
end
local function EncodePayload(t)
    for i = #nibbles, 1, -1 do nibbles[i] = nil end
    for _, f in ipairs(MountNavFields) do
        if f.kind == "flags" then
            local v = 0
            for i, flagName in ipairs(f.flags) do
                if t[flagName] then v = v + 2 ^ (i - 1) end
            end
            PushBits(v, f.bits)
        elseif f.kind == "charges" then
            local count = math.min(t.charges or 0, 15)
            local frac  = math.min(math.floor((t.charge_frac or 0) * 16), 15)
            PushBits(count * 16 + frac, f.bits)
        else
            PushBits(Quantize(t[f.name] or 0, f.bits, f.scale, f.offset), f.bits)
        end
    end
    while #nibbles % 3 ~= 0 do nibbles[#nibbles + 1] = 0 end
end
```

## `src/mountnav/telemetry/decoder.py` (рядки 104–164)

Декодування телеметричної смуги із захопленого кадру

```python
def _unpack(nibbles: list[int]) -> tuple[int, Telemetry]:
    pos = 0
    def take(bits: int) -> int:
        nonlocal pos
        v = 0
        for _ in range(bits // 4):
            v = (v << 4) | nibbles[pos]
            pos += 1
        return v
    values: dict[str, float | int | bool] = {}
    for f in F.FIELDS:
        raw = take(f.bits)
        if f.kind == "flags":
            for i, flag in enumerate(f.flags):
                if not flag.startswith("spare"):
                    values[flag] = bool(raw & (1 << i))
        elif f.kind == "charges":
            values[f.name] = (raw >> 4) + (raw & 0xF) / 16.0
        else:
            values[f.name] = raw * f.scale + f.offset
    seq = int(values.pop("seq"))
    values["ring_index"] = int(values["ring_index"])
    return seq, Telemetry(**values)
def decode_strip(image: np.ndarray) -> DecodedStrip | None:
    origin = locate_strip(image)
    if origin is None:
        log.debug("strip: MAGIC not found")
        return None
    samples = _sample_blocks(image, *origin)
    if samples is None:
        log.debug("strip: image too small for full strip at %s", origin)
        return None
    cal = samples[1 : 1 + F.CAL_BLOCKS]
    lut = build_lut(cal)
    def to_nibbles(block_colors: np.ndarray) -> list[int]:
        bytes_ = np.clip(block_colors.round(), 0, 255).astype(np.uint8)
        return [int(lut[c, bytes_[i, c]]) for i in range(len(bytes_)) for c in range(3)]
    if tuple(to_nibbles(samples[0:1])) != F.MAGIC:
        log.debug("strip: MAGIC failed calibrated re-check")
        return None
    payload_start = 1 + F.CAL_BLOCKS
    payload = to_nibbles(samples[payload_start : payload_start + F.PAYLOAD_BLOCKS])
    ck = to_nibbles(samples[-1:])
    checksum = (ck[0] << 8) | (ck[1] << 4) | ck[2]
    if sum(payload) % 4096 != checksum:
        log.debug("strip: checksum mismatch")
        return None
    seq, telem = _unpack(payload[: F.PAYLOAD_NIBBLES])
    return DecodedStrip(seq=seq, telem=telem)
```

## `src/mountnav/schemas.py` (рядки 17–85)

Незмінні структури даних — контракт між стадіями конвеєра

```python
@dataclass(frozen=True)
class Telemetry:
    x: float
    y: float
    facing: float
    glide_speed: float
    ground_speed: float
    charges: float
    is_gliding: bool
    can_glide: bool
    is_flying: bool
    is_falling: bool
    in_race: bool
    race_starting: bool
    race_time: float
    ring_index: int
    game_time: float
@dataclass(frozen=True)
class Frame:
    seq: int
    t_capture: float
    image: np.ndarray
    telem: Telemetry | None
@dataclass(frozen=True)
class Perception:
    seq: int
    t_infer_end: float
    latency_ms: float
    target_uv: tuple[float, float] | None
    target_scale: float
    target_visible_p: float
    traversability: np.ndarray | None
@dataclass(frozen=True)
class NavTarget:
    uv: tuple[float, float]
    uv_rate: tuple[float, float]
    range_proxy: float
    confidence: float
    age_ms: float
@dataclass(frozen=True)
class Action:
    dyaw: float
    dpitch: float
    ability: Literal["none", "surge", "ascent", "whirl", "brake"]
    source: str
    state: str
    mouse_left: bool
    mouse_right: bool
    keys_held: tuple[str, ...]
@dataclass(frozen=True)
class Tick:
    seq: int
    t_tick: float
    telem: Telemetry | None
    perception: Perception | None
    target: NavTarget | None
    action: Action
```

## `src/mountnav/perception/base.py`

Контракт детектора

```python
from __future__ import annotations
from typing import Protocol
from mountnav.schemas import Frame, Perception
class Detector(Protocol):
    def detect(self, frame: Frame) -> Perception: ...
```

## `src/mountnav/perception/fallback.py`

Композиція двох детекторів із резервуванням

```python
from __future__ import annotations
from time import perf_counter
from mountnav.perception.base import Detector
from mountnav.schemas import Frame, Perception
class FallbackDetector:
    def __init__(self, primary: Detector, secondary: Detector) -> None:
        self.primary = primary
        self.secondary = secondary
    def detect(self, frame: Frame) -> Perception:
        t_start = perf_counter()
        result = self.primary.detect(frame)
        if result.target_uv is None:
            result = self.secondary.detect(frame)
        latency_ms = (perf_counter() - t_start) * 1000.0
        return Perception(seq=frame.seq, t_infer_end=perf_counter(), latency_ms=latency_ms,
                           target_uv=result.target_uv, target_scale=result.target_scale,
                           target_visible_p=result.target_visible_p,
                           traversability=result.traversability)
```

## `src/mountnav/tracking/tracker.py`

Супроводження цілі: драбина станів за часом від останнього спостереження

```python
from __future__ import annotations
import math
from mountnav.schemas import NavTarget, Perception, Telemetry
VISIBLE = "VISIBLE"
LOST = "LOST"
STALLED = "STALLED"
DISMOUNTED = "DISMOUNTED"
ABORT = "ABORT"
def _range_proxy(target_scale: float) -> float:
    return math.exp(-target_scale)
class Tracker:
    def __init__(self, visibility_threshold: float = 0.5,
                 lost_after_ms: float = 300.0,
                 stalled_after_ms: float = 2000.0,
                 abort_after_ms: float = 10000.0) -> None:
        self.visibility_threshold = visibility_threshold
        self.lost_after_ms = lost_after_ms
        self.stalled_after_ms = stalled_after_ms
        self.abort_after_ms = abort_after_ms
        self.state = VISIBLE
        self._last_uv: tuple[float, float] | None = None
        self._last_rate: tuple[float, float] = (0.0, 0.0)
        self._last_range_proxy: float = 0.0
        self._last_confidence: float = 0.0
        self._last_detect_t: float | None = None
    def update(self, perception: Perception | None, t_now: float,
               telem: Telemetry | None) -> NavTarget | None:
        if telem is not None and not telem.is_gliding and not telem.is_flying \
                and not telem.is_falling:
            self.state = DISMOUNTED
            return None
        fresh = (perception is not None and perception.target_uv is not None
                  and perception.target_visible_p >= self.visibility_threshold)
        if fresh:
            uv = perception.target_uv
            if self._last_uv is not None and self._last_detect_t is not None:
                dt = t_now - self._last_detect_t
                rate = ((uv[0] - self._last_uv[0]) / dt,
                         (uv[1] - self._last_uv[1]) / dt) if dt > 0 else (0.0, 0.0)
            else:
                rate = (0.0, 0.0)
            self._last_uv = uv
            self._last_rate = rate
            self._last_range_proxy = _range_proxy(perception.target_scale)
            self._last_confidence = perception.target_visible_p
            self._last_detect_t = t_now
            self.state = VISIBLE
            return NavTarget(uv=uv, uv_rate=rate, range_proxy=self._last_range_proxy,
                              confidence=self._last_confidence, age_ms=0.0)
        if self._last_uv is None:
            self.state = LOST
            return None
        age_ms = (t_now - self._last_detect_t) * 1000.0
        extrapolated = (
            max(-1.0, min(1.0, self._last_uv[0] + self._last_rate[0] * (age_ms / 1000.0))),
            max(-1.0, min(1.0, self._last_uv[1] + self._last_rate[1] * (age_ms / 1000.0))),
        )
        if age_ms <= self.lost_after_ms:
            self.state = VISIBLE
        elif age_ms <= self.stalled_after_ms:
            self.state = LOST
        elif age_ms <= self.abort_after_ms:
            self.state = STALLED
        else:
            self.state = ABORT
        return NavTarget(uv=extrapolated, uv_rate=self._last_rate,
                          range_proxy=self._last_range_proxy,
                          confidence=self._last_confidence, age_ms=age_ms)
```

## `src/mountnav/planning/pursuit.py`

Детермінований регулятор чистого переслідування

```python
from __future__ import annotations
from mountnav.schemas import NavTarget
class PurePursuit:
    def __init__(self, k_p: float = 30.0, k_lead: float = 1.0) -> None:
        self.k_p = k_p
        self.k_lead = k_lead
    def steer(self, target: NavTarget | None) -> tuple[float, float]:
        if target is None:
            return 0.0, 0.0
        u, v = target.uv
        rate_u, rate_v = target.uv_rate
        dyaw = self.k_p * u + self.k_lead * rate_u
        dpitch = self.k_p * v + self.k_lead * rate_v
        return dyaw, dpitch
```

## `src/mountnav/policy/model.py` (рядки 93–150)

Політика дій: конструктор, параметри ковзного гейта

```python
         input_hw: tuple[int, int] = DEFAULT_INPUT_HW,
         vec_embed: int | None = None,
         img_embed: int | None = None,
         gate_col: int = -1,
         gate_alpha: float = 0.0,
         freeze_backbone: bool = False,
         vec_drop: tuple[int, ...] = (),
         vec_scale: tuple[tuple[int, float], ...] = (),
         gate_cols: tuple[int, ...] = ()) -> None:
super().__init__()
self.input_dim = input_dim
self.horizon = horizon
self.hidden = hidden
self.input_hw = tuple(input_hw)
self.vec_embed = int(vec_embed) if vec_embed else self.VEC_EMBED
self.img_embed = int(img_embed) if img_embed else 0
self.gate_col = int(gate_col)
self.gate_alpha = float(gate_alpha)
self.freeze_backbone = bool(freeze_backbone)
self.vec_drop = tuple(int(c) for c in vec_drop)
self.vec_scale = tuple((int(c), float(f)) for c, f in vec_scale)
self.gate_cols = tuple(int(c) for c in gate_cols)
weights = ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
self.backbone = resnet18(weights=weights)
self.backbone.fc = nn.Identity()
self.vec_encoder = nn.Sequential(nn.Linear(input_dim, self.vec_embed), nn.ReLU())
```

## `src/mountnav/policy/model.py` (рядки 197–226)

Політика дій: ковзний гейт та об'єднання гілок зображення й вектора

```python
def forward(self, images: torch.Tensor, vectors: torch.Tensor) -> torch.Tensor:
    img = self.img_encoder(self.backbone(images))
    cols = self.gate_cols or ((self.gate_col,) if self.gate_col >= 0 else ())
    if cols:
        present = vectors[:, list(cols)].max(dim=1, keepdim=True).values
        img = img * (1.0 - (1.0 - self.gate_alpha) * present)
    vec = vectors * self.vec_keep if (self.vec_drop or self.vec_scale) else vectors
    fused = torch.cat([img, self.vec_encoder(vec)], dim=1)
    return self.head(fused).view(-1, self.horizon, 2)
```

## `src/mountnav/policy/chunks.py`

Формування навчальних фрагментів; відкидання фрагментів на межі керування

```python
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from mountnav.actuation.uinput_actuator import DEG_PER_COUNT
from mountnav.schemas import Tick
@dataclass(frozen=True)
class ChunkSample:
    episode_dir: str
    frame_idx: int
    target: np.ndarray
    prev_action: np.ndarray
def extract_chunks(episode_dir: str | Path, ticks: list[Tick], horizon: int,
                   stride: int = 1, require_rmb: bool = True,
                   require_in_race: bool = True,
                   require_source: str | None = "human",
                   target_shift: int = 1,
                   max_gap_s: float = 0.5) -> list[ChunkSample]:
    if horizon < 1:
        raise ValueError(f"horizon must be >= 1, got {horizon}")
    if target_shift < 1:
        raise ValueError(f"target_shift must be >= 1 (causality), got {target_shift}")
    episode_dir = str(episode_dir)
    samples: list[ChunkSample] = []
    for t in range(0, len(ticks) - horizon - (target_shift - 1), stride):
        obs = ticks[t]
        if require_source is not None and obs.action.source != require_source:
            continue
        if require_in_race and (obs.telem is None or not obs.telem.in_race):
            continue
        chunk_ticks = ticks[t + target_shift: t + target_shift + horizon]
        if require_source is not None and any(
                ct.action.source != require_source for ct in chunk_ticks):
            continue
        span = [obs, *chunk_ticks]
        if any(b.t_tick - a.t_tick > max_gap_s
               for a, b in zip(span, span[1:])):
            continue
        if require_rmb and not all(ct.action.mouse_right for ct in chunk_ticks):
            continue
        target = np.array(
            [(ct.action.dyaw * DEG_PER_COUNT, ct.action.dpitch * DEG_PER_COUNT)
             for ct in chunk_ticks], dtype=np.float32)
        prev_action = np.array(
            (obs.action.dyaw * DEG_PER_COUNT, obs.action.dpitch * DEG_PER_COUNT),
            dtype=np.float32)
        samples.append(ChunkSample(episode_dir=episode_dir, frame_idx=t,
                                   target=target, prev_action=prev_action))
    return samples
```

## `src/mountnav/policy/live_chunked.py` (рядки 136–216)

Часове усереднення перекритих планів керування

```python
def __init__(self, plan_tick_s: float = DEFAULT_PLAN_TICK_S,
             decay: float = 0.3, max_plans: int = 8) -> None:
    self.plan_tick_s = plan_tick_s
    self.decay = decay
    self.max_plans = max_plans
    self._plans: list[list] = []
    self.generation = 0
    self.step_index = -1
    self.n_active = 0
def set_chunk(self, chunk: np.ndarray, initial_cursor: float = 0.0) -> None:
    self._plans.insert(0, [np.asarray(chunk, dtype=np.float32),
                           max(0.0, initial_cursor)])
    del self._plans[self.max_plans:]
    self.generation += 1
@property
def chunk(self):
    return self._plans[0][0] if self._plans else None
@property
def cursor(self) -> float:
    return self._plans[0][1] if self._plans else 0.0
@property
def exhausted(self) -> bool:
    return not self._plans
def advance(self, dt: float) -> tuple[float, float]:
    if not self._plans or dt <= 0.0:
        self.n_active = 0
        return 0.0, 0.0
    total = np.zeros(2, dtype=np.float64)
    weight_sum = 0.0
    alive: list[list] = []
    for i, (chunk, cursor) in enumerate(self._plans):
        span_end = len(chunk) * self.plan_tick_s
        if cursor < span_end:
            w = math.exp(-self.decay * i)
            total += w * chunk_window_degrees(chunk, self.plan_tick_s,
                                              cursor, cursor + dt)
            weight_sum += w
            if i == 0:
                self.step_index = min(int(cursor // self.plan_tick_s),
                                      len(chunk) - 1)
        new_cursor = cursor + dt
        if new_cursor < span_end:
            alive.append([chunk, new_cursor])
    self._plans = alive
    self.n_active = len(alive)
    if weight_sum <= 0.0:
        return 0.0, 0.0
    degrees = total / weight_sum
    return float(degrees[0] / dt), float(degrees[1] / dt)
```

## `src/mountnav/actuation/speed_control.py` (рядки 58–118)

Правилове керування швидкістю: порогові величини

```python
SLOW_SPEED = 35.0
SLOW_CLEAR_SPEED = 45.0
SLOW_REARM_S = 8.0
FALL_SPEED = 20.0
ESCALATE_AFTER = 2
RECHARGE_BELOW = 3.0
IMPACT_LOSS = 50.0
LOSS_WINDOW_S = 0.5
GROUND_HOLD_S = 0.5
IMPACT_HOLD_S = 1.0
COOLDOWN_S = 1.5
```

## `src/mountnav/actuation/speed_control.py` (рядки 197–331)

Правилове керування швидкістю: функція ухвалення рішення

```python
def decide(self, t: float, telem) -> str | None:
    c, s = self.config, self.state
    s.reason = ""
    if not c.enabled or telem is None:
        s.reason = "disabled" if not c.enabled else "no telemetry"
        return None
    get = (telem.get if isinstance(telem, dict)
           else lambda k, d=None: getattr(telem, k, d))
    if c.require_in_race and not get("in_race"):
        s.reason = "not in race"
        return None
    speed = get("glide_speed")
    gliding, falling = bool(get("is_gliding")), bool(get("is_falling"))
    grounded = not gliding and not falling
    charges = get("charges")
    if not grounded:
        s.ground_since = None
    elif s.ground_since is None:
        s.ground_since = t
    if speed is not None and self._window_drop(t, float(speed)) >= c.impact_loss:
        s.last_impact_t = t
        if not (grounded and t - s.ground_since >= c.ground_hold_s):
            s.reason = "impact — suppressing"
            return None
    if speed is not None and float(speed) >= c.slow_clear_speed:
        s.slow_armed = True
        s.unrecovered = 0
    elif (not s.slow_armed and c.slow_rearm_s is not None
            and s.slow_press_t is not None
            and t - s.slow_press_t >= c.slow_rearm_s):
        s.slow_armed = True
    settled = (grounded and s.ground_since is not None
               and t - s.ground_since >= c.ground_hold_s)
    if not settled:
        if s.last_impact_t is not None and t - s.last_impact_t < c.impact_hold_s:
            s.reason = "recovering from impact"
            return None
        if s.last_press_t is not None and t - s.last_press_t < c.cooldown_s:
            s.reason = "cooldown"
            return None
    else:
        if (s.last_ground_press_t is not None
                and t - s.last_ground_press_t < c.ground_cooldown_s):
            s.reason = "ground cooldown"
            return None
    low_charges = charges is not None and float(charges) < c.min_charges
    if low_charges and not self._wants_recharge(charges):
        s.reason = "no charges"
        return None
    if settled:
        return self._fire(t, "ascent", "grounded")
    deep = (speed is not None and float(speed) < c.fall_speed
            and not grounded)
    if not low_charges and (falling or deep):
        why = "falling" if falling else f"falling ({float(speed):.1f})"
        return self._fire(t, self._rescue_ability(), why)
    if speed is not None and float(speed) < c.slow_speed and s.slow_armed \
            and not grounded and not low_charges:
        s.slow_armed = False
        s.slow_press_t = t
        return self._fire(t, self._rescue_ability(), f"slow ({float(speed):.1f})")
    if self._wants_recharge(charges):
        return self._fire(t, "brake", f"recharge ({float(charges):.1f})")
    s.reason = "nothing to do"
    return None
def _wants_recharge(self, charges) -> bool:
    c = self.config
    return (c.recharge_below is not None and charges is not None
            and float(charges) < c.recharge_below)
def _rescue_ability(self) -> str:
    return ("whirl" if self.state.unrecovered >= self.config.escalate_after
            else "surge")
```

## `src/mountnav/recorder/writer.py` (рядки 49–138)

Запис та читання сесії: кадри, потік станів, метадані

```python
class EpisodeWriter:
    def __init__(self, episode_dir: Path, frame_shape: tuple[int, int, int],
                 manifest: dict) -> None:
        self.dir = Path(episode_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.frame_shape = frame_shape
        self._frames_f = open(self.dir / "frames.bin", "wb")
        self._ticks_f = open(self.dir / "ticks.jsonl", "w")
        self.n_frames = 0
        self.decode_failures = 0
        self.addon_seq_gaps: list[tuple[int, int, int]] = []
        self._last_good_seq: int | None = None
        self._manifest = {"fields_sha": FIELDS_SHA, **dict(manifest)}
        self._closed = False
    def write(self, image: np.ndarray, tick: Tick) -> None:
        if image.shape != self.frame_shape:
            raise ValueError(f"frame shape {image.shape} != episode shape {self.frame_shape}")
        if image.dtype != np.uint8:
            raise ValueError(f"frame dtype {image.dtype} != uint8")
        self._frames_f.write(np.ascontiguousarray(image).tobytes())
        self.n_frames += 1
        if tick.seq == -1:
            self.decode_failures += 1
        else:
            if self._last_good_seq is not None:
                gap = (tick.seq - self._last_good_seq) % SEQ_WRAP
                if gap > 1:
                    self.addon_seq_gaps.append((self._last_good_seq, tick.seq, gap - 1))
            self._last_good_seq = tick.seq
        self._ticks_f.write(json.dumps(asdict(tick)) + "\n")
        self._ticks_f.flush()
    def close(self) -> dict:
        if self._closed:
            return self._manifest
        self._frames_f.close()
        self._ticks_f.close()
        self._manifest.update({
            "n_frames": self.n_frames,
            "frame_shape": list(self.frame_shape),
            "decode_failures": self.decode_failures,
            "dropped_tick_fraction": self.decode_failures / max(self.n_frames, 1),
            "addon_seq_gaps": self.addon_seq_gaps,
            "addon_seq_gaps_missed_total": sum(g[2] for g in self.addon_seq_gaps),
        })
        (self.dir / "manifest.json").write_text(json.dumps(self._manifest, indent=2))
        self._closed = True
        return self._manifest
    @property
    def manifest(self) -> dict:
        return self._manifest
def _tick_from_dict(row: dict) -> Tick:
    telem = Telemetry(**row["telem"]) if row["telem"] is not None else None
    action_row = {**row["action"], "keys_held": tuple(row["action"]["keys_held"])}
    action = Action(**action_row)
    return Tick(
        seq=row["seq"], t_tick=row["t_tick"], telem=telem,
        perception=row["perception"], target=row["target"],
        action=action, stage_latency_ms=row["stage_latency_ms"],
    )
def read_episode(episode_dir: Path) -> tuple[dict, np.memmap, list[Tick]]:
    d = Path(episode_dir)
    manifest = json.loads((d / "manifest.json").read_text())
    h, w, c = manifest["frame_shape"]
    n = manifest["n_frames"]
    frames = np.memmap(d / "frames.bin", dtype=np.uint8, mode="r", shape=(n, h, w, c))
    ticks = [_tick_from_dict(json.loads(line))
             for line in (d / "ticks.jsonl").read_text().splitlines()]
    return manifest, frames, ticks
```
