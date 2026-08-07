"""Offline scoring (PROJECT.md §5.3, §6 Phase 3). Because human and agent
runs share a schema, a replayed run can be scored against the human's on
the same ticks with no live flying involved.

`ring_center_error` needs ground-truth ring position, which nothing in the
project produces automatically: there's no sanctioned API for it, and full
geometric reprojection from world coordinates is a dead end anyway -
altitude and camera pitch are both already-documented lost telemetry
(PROJECT.md §3.1: `UnitPosition` returns z=0 in the open world, `GetUnitPitch`
was removed in patch 7.1). The practical path is manual annotation of a
small sample (`scripts/label_frames.py`) - `ring_center_error` here consumes
that label format directly. It does not implement the "binned by
range_proxy" part of §5.3's wording as a fixed bucketing scheme; it returns
per-label `(error_px, range_proxy)` records so real bin edges can be chosen
once there's an actual error distribution to look at, rather than guessed
at now.
"""
from __future__ import annotations

import math

import numpy as np

from mountnav.actuation.null import NullActuator
from mountnav.loop.replay_driver import run_replay
from mountnav.planning.pursuit import PurePursuit
from mountnav.replay.reader import EpisodeReader
from mountnav.schemas import Tick
from mountnav.tracking.tracker import Tracker


def _rmse(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.sqrt(np.mean((a - b) ** 2)))


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    if np.std(a) == 0 or np.std(b) == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def steering_agreement(agent_ticks: list[Tick], human_ticks: list[Tick]) -> dict:
    """RMSE and correlation of dyaw/dpitch, agent vs. human, over one run."""
    assert len(agent_ticks) == len(human_ticks), "ticks must come from the same episode"
    agent_dyaw = np.array([t.action.dyaw for t in agent_ticks])
    human_dyaw = np.array([t.action.dyaw for t in human_ticks])
    agent_dpitch = np.array([t.action.dpitch for t in agent_ticks])
    human_dpitch = np.array([t.action.dpitch for t in human_ticks])

    return {
        "rmse_dyaw": _rmse(agent_dyaw, human_dyaw),
        "rmse_dpitch": _rmse(agent_dpitch, human_dpitch),
        "corr_dyaw": _corr(agent_dyaw, human_dyaw),
        "corr_dpitch": _corr(agent_dpitch, human_dpitch),
    }


def ability_timing(agent_ticks: list[Tick], human_ticks: list[Tick],
                    window_ms: float = 200.0) -> dict:
    """Precision/recall of agent ability events against human ones, matched
    by type within +/-window_ms. `Action.ability` is edge-triggered (set on
    the tick a key was freshly pressed, not held), so each non-"none" entry
    already is a discrete event - no de-duplication needed."""
    human_events = [(t.t_tick, t.action.ability) for t in human_ticks if t.action.ability != "none"]
    agent_events = [(t.t_tick, t.action.ability) for t in agent_ticks if t.action.ability != "none"]

    matched_human: set[int] = set()
    tp = 0
    for a_t, a_ability in agent_events:
        for i, (h_t, h_ability) in enumerate(human_events):
            if i in matched_human or h_ability != a_ability:
                continue
            if abs(h_t - a_t) * 1000.0 <= window_ms:
                matched_human.add(i)
                tp += 1
                break

    fp = len(agent_events) - tp
    fn = len(human_events) - tp
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if (tp + fp) > 0 else float("nan"),
        "recall": tp / (tp + fn) if (tp + fn) > 0 else float("nan"),
    }


def ring_center_error(agent_ticks: list[Tick], labels: list[dict],
                       image_size: tuple[int, int]) -> dict:
    """`labels`: this episode's subset of scripts/label_frames.py's output
    (entries with "frame_idx" and "uv", uv=None meaning "no ring visible" -
    those are skipped, there's nothing to measure distance to)."""
    w, h = image_size
    records = []
    for lbl in labels:
        gt_uv = lbl["uv"]
        if gt_uv is None:
            continue
        tick = agent_ticks[lbl["frame_idx"]]
        pred_uv = tick.perception.target_uv if tick.perception is not None else None
        range_proxy = tick.target.range_proxy if tick.target is not None else None
        error_px = None
        if pred_uv is not None:
            dx_px = (pred_uv[0] - gt_uv[0]) * (w / 2)
            dy_px = (pred_uv[1] - gt_uv[1]) * (h / 2)
            error_px = math.hypot(dx_px, dy_px)
        records.append({"frame_idx": lbl["frame_idx"], "error_px": error_px,
                         "range_proxy": range_proxy})

    found = [r["error_px"] for r in records if r["error_px"] is not None]
    return {
        "records": records,
        "n_labels_with_ring": len(records),
        "n_missed": len(records) - len(found),
        "mean_error_px": sum(found) / len(found) if found else None,
    }


def latency_sensitivity_sweep(reader: EpisodeReader, detector, pursuit: PurePursuit,
                               human_ticks: list[Tick], ks: list[int]) -> list[dict]:
    """§5.3: "artificially delay Perception by k ticks in replay and plot
    steering error vs k." Produces the (k, error) data; actual plotting is
    left to whatever figure pipeline exists when this is used for real
    (Phase 2's PNG export is still deferred, and no plotting dependency has
    been added to pyproject.toml yet)."""
    results = []
    for k in ks:
        agent_ticks = run_replay(reader, detector, Tracker(), pursuit, NullActuator(),
                                  perception_delay_ticks=k)
        results.append({"k": k, **steering_agreement(agent_ticks, human_ticks)})
    return results
