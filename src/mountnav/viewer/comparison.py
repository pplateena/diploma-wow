"""Pipeline predictions for the timeline's recorded-vs-predicted overlay
(T2, docs/deprecated/planning/DONE_label_view_ui_tasks.md) - pure prediction logic kept out of Tk
callbacks per the doc's own convention reminder, so it's importable/
testable without a display.

Two pipeline kinds, both exposing `.id`/`.name`/`.color`/`.kind` and a
single blocking `predict(episode_dir, ticks, frames, idx)` method the
background worker in `timeline_screen.py` calls per frame (same shape as
that screen's existing single-detector `_launch_detection`):

- `PursuitPipeline`: a detector (optionally `FallbackDetector`-wrapped,
  built the same way T1's main+fallback panel pair is) + a tracker-less
  `PurePursuit.steer()` call on that one frame's raw detection - NOT the
  exact live behavior (no extrapolation/lead from history the way the
  real `Tracker` provides it).
- `PolicyPipeline`: a loaded checkpoint (`load_policy`, any kind). Frame
  policies forward directly on the image; vector/hybrid policies need the
  episode's cached detections (`scripts/cache_detections.py`) - built
  once per episode and reused across frames, matching the order training
  actually normalizes in (`mountnav.policy.training`: normalize the base
  per-tick matrix, *then* stack history), not the other way around.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import torch

from mountnav.actuation.uinput_actuator import DEG_PER_COUNT
from mountnav.perception.fallback import FallbackDetector
from mountnav.planning.pursuit import PurePursuit
from mountnav.policy.dataset import preprocess_frame
from mountnav.policy.features import (
    FeatureConfig, apply_normalization, build_base_matrix, stack_history, stream_columns)
from mountnav.policy.live import DEFAULT_PLAN_TICK_S
from mountnav.policy.model import load_policy
from mountnav.policy.training import load_cache
from mountnav.stages import default_stage, stage_dir
from mountnav.schemas import Frame, NavTarget, Tick
from mountnav.viewer.label_colors import DECISION_COLORS
from mountnav.viewer.labels_io import CURRENT

# green first (existing single-detector overlay already uses orange for its
# prediction circle and gold for ground truth - this list avoids both).
_LEGEND_COLORS = ["#39ff6a", "#39d9ff", "#f2e94c", "#ff5fd6", "#a06bff", "#ff9040"]


def next_color(n_existing: int) -> str:
    return _LEGEND_COLORS[n_existing % len(_LEGEND_COLORS)]


def recorded_deg_s(ticks: list[Tick], idx: int) -> tuple[float, float]:
    """The episode's own recorded action at `idx`, normalized to deg/s.
    `Tick.action.dyaw/dpitch` means different things by episode type
    (docs/deprecated/planning/DONE_label_view_ui_tasks.md UNITS section): human recordings store
    raw evdev counts accumulated that tick (degrees = counts x
    DEG_PER_COUNT, then / tick_dt to get a rate); live-agent recordings
    already store commanded deg/s rates directly."""
    action = ticks[idx].action
    if action.source != "human":
        return action.dyaw, action.dpitch
    if idx == 0:
        return 0.0, 0.0
    dt = ticks[idx].t_tick - ticks[idx - 1].t_tick
    if dt <= 0:
        return 0.0, 0.0
    return action.dyaw * DEG_PER_COUNT / dt, action.dpitch * DEG_PER_COUNT / dt


def pursuit_deg_s(perception, k_p: float, k_lead: float) -> tuple[float, float] | None:
    """Tracker-less pure-pursuit response to one frame's raw detection."""
    if perception is None or perception.target_uv is None:
        return None
    target = NavTarget(uv=perception.target_uv, uv_rate=(0.0, 0.0),
                        range_proxy=math.exp(-perception.target_scale),
                        confidence=perception.target_visible_p, age_ms=0.0)
    return PurePursuit(k_p, k_lead).steer(target)


class PursuitPipeline:
    kind = "pursuit"

    def __init__(self, id: int, name: str, color: str, detector, k_p: float,
                 k_lead: float) -> None:
        self.id = id
        self.name = name
        self.color = color
        self.detector = detector
        self.k_p = k_p
        self.k_lead = k_lead

    def decision_dots(self, episode_dir: Path, ticks: list[Tick],
                      idx: int) -> list[dict]:
        """Where this policy was actually looking on frame `idx`.

        Read out of the base feature matrix rather than re-queried from the
        cache: these are the exact `u, v` that entered the network, so a dot
        that sits somewhere surprising is evidence about the policy's input
        and not about a second code path that might disagree with it.

        A stream that has never fired is skipped entirely - `u, v` are 0, 0
        until the first detection, and a dot at screen centre would read as
        "the policy is looking straight ahead" when it means the opposite.
        Stale streams ARE included: flying on a detection from a second ago
        is exactly the case worth seeing.

        Frame policies see pixels, not detections, so they have no dots.
        """
        if self.policy.kind == "frame":
            return []
        self._ensure_features(episode_dir, ticks)
        row = self._base_mat[idx]
        dots = []
        for cls, col in stream_columns(self._feature_cfg):
            u, v, fresh = float(row[col]), float(row[col + 1]), float(row[col + 2])
            if u == 0.0 and v == 0.0 and fresh == 0.0:
                continue        # never seen - not a detection at screen centre
            dots.append({"uv": (u, v),
                         "color": DECISION_COLORS.get(cls, DECISION_COLORS[CURRENT])})
        return dots

    def predict(self, episode_dir: Path, ticks: list[Tick], frames,
                idx: int) -> tuple[float, float] | None:
        tick = ticks[idx]
        perception = self.detector.detect(
            Frame(seq=tick.seq, t_capture=tick.t_tick, image=frames[idx], telem=tick.telem))
        return pursuit_deg_s(perception, self.k_p, self.k_lead)


def _assert_cache_matches(cfg: FeatureConfig, cache_rows: list[dict], stage: str) -> None:
    """Refuse a cache that cannot express what the feature config asks for.

    A v2 cache (boxes without a class name) fed to a `per_class` config is
    not an error anywhere downstream - class-less boxes are `current` by
    definition, so the `next` stream just stays empty forever and the
    coherence pass never fires. The policy then predicts from a silently
    halved input and the UI draws the result as if it meant something.
    Failing loudly is the only way that gets noticed."""
    if not (cfg.per_class or cfg.coherence_select):
        return
    if any(len(b) > 5 for row in cache_rows for b in row.get("yolo", [])):
        return
    raise ValueError(
        f"policy needs per-class detections but the '{stage}' cache has none "
        f"(v2 format, boxes carry no class). Re-cache this episode with "
        f"scripts/hybrid/cache_detections.py, or preview a policy trained on "
        f"this stage.")


class PolicyPipeline:
    kind = "policy"

    def __init__(self, id: int, name: str, color: str, weights_path: Path) -> None:
        self.id = id
        self.name = name
        self.color = color
        self.policy = load_policy(weights_path)
        self._device = "cuda" if torch.cuda.is_available() else "cpu"
        self.policy.to(self._device)

        self._feature_episode: str | None = None
        self._feature_cfg: FeatureConfig | None = None
        self._norm_mat: np.ndarray | None = None
        # un-normalized, because the dots are drawn in screen coordinates -
        # the normalized matrix is in whatever units training happened to
        # standardize to and means nothing on an image
        self._base_mat: np.ndarray | None = None
        self._feature_error: Exception | None = None

    def _ensure_features(self, episode_dir: Path, ticks: list[Tick]) -> None:
        """Builds+normalizes the whole episode's base feature matrix once
        (cached until `episode_dir` changes) - re-raises a cached
        `FileNotFoundError` on repeat calls instead of re-reading the
        cache file every scrubbed frame."""
        ep_str = str(episode_dir)
        if self._feature_episode == ep_str:
            if self._feature_error is not None:
                raise self._feature_error
            return
        self._feature_episode = ep_str
        self._feature_error = None
        try:
            cfg = FeatureConfig.from_dict(self.policy.meta["feature_config"])
            # The checkpoint's OWN stage, not the process default. `load_cache`
            # used to default to a hardcoded `mvp`, so a hybrid policy previewed
            # here was being fed the mvp cache: v2 rows whose boxes carry no
            # class. With `per_class` that silently zeroes the whole `next`
            # block and no-ops the coherence pass, and the policy renders a
            # confident, nearly constant arrow built from half-dead input.
            # Nothing raised - which is why this needs the explicit check
            # below rather than trusting the path to be right.
            stage = self.policy.meta.get("stage") or default_stage()
            cache_rows = load_cache(episode_dir, stage_dir("policy_cache", stage))
            _assert_cache_matches(cfg, cache_rows, stage)
            base_mat, _ = build_base_matrix(ticks, cache_rows, cfg)
            mean = np.array(self.policy.meta["norm_mean"], dtype=np.float32)
            std = np.array(self.policy.meta["norm_std"], dtype=np.float32)
            self._feature_cfg = cfg
            self._base_mat = base_mat
            self._norm_mat = apply_normalization(base_mat, mean, std)
        except FileNotFoundError as exc:
            self._feature_error = exc
            raise

    def decision_dots(self, episode_dir: Path, ticks: list[Tick],
                      idx: int) -> list[dict]:
        """Where this policy was actually looking on frame `idx`.

        Read out of the base feature matrix rather than re-queried from the
        cache: these are the exact `u, v` that entered the network, so a dot
        that sits somewhere surprising is evidence about the policy's input
        and not about a second code path that might disagree with it.

        A stream that has never fired is skipped entirely - `u, v` are 0, 0
        until the first detection, and a dot at screen centre would read as
        "the policy is looking straight ahead" when it means the opposite.
        Stale streams ARE included: flying on a detection from a second ago
        is exactly the case worth seeing.

        Frame policies see pixels, not detections, so they have no dots.
        """
        if self.policy.kind == "frame":
            return []
        self._ensure_features(episode_dir, ticks)
        row = self._base_mat[idx]
        dots = []
        for cls, col in stream_columns(self._feature_cfg):
            u, v, fresh = float(row[col]), float(row[col + 1]), float(row[col + 2])
            if u == 0.0 and v == 0.0 and fresh == 0.0:
                continue        # never seen - not a detection at screen centre
            dots.append({"uv": (u, v),
                         "color": DECISION_COLORS.get(cls, DECISION_COLORS[CURRENT])})
        return dots

    def predict(self, episode_dir: Path, ticks: list[Tick], frames,
                idx: int) -> tuple[float, float] | None:
        with torch.no_grad():
            if self.policy.kind == "frame":
                image_t = preprocess_frame(frames[idx], self.policy.input_hw) \
                    .unsqueeze(0).to(self._device)
                chunk = self.policy(image_t)[0]
            else:
                self._ensure_features(episode_dir, ticks)
                feat = stack_history(self._norm_mat, idx, self._feature_cfg.history)
                feat_t = torch.from_numpy(feat).unsqueeze(0).to(self._device)
                if self.policy.kind == "hybrid":
                    image_t = preprocess_frame(frames[idx], self.policy.input_hw) \
                        .unsqueeze(0).to(self._device)
                    chunk = self.policy(image_t, feat_t)[0]
                else:
                    chunk = self.policy(feat_t)[0]
        step0 = chunk[0].detach().cpu().numpy()
        # degrees per plan tick -> deg/s
        return float(step0[0]) / DEFAULT_PLAN_TICK_S, float(step0[1]) / DEFAULT_PLAN_TICK_S
