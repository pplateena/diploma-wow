#!/usr/bin/env python3
"""Рис. 3.2 — distribution of control-loop tick intervals, eval17 / eval18 / eval10.

Reads `t_capture` from each flight's `policy.jsonl` (one row per control tick,
written in the same loop iteration as the tick, `policy/live_chunked.py`).
Read-only: nothing under `data/` is written; `frames.bin` is never opened.
The only output is the PNG next to this script.

    .venv/bin/python -u docs/academic/thesis/figures/fig_3_2_tick_intervals.py

Run from the repository root (so `data/episodes` resolves).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FixedFormatter, NullFormatter

EP = Path("data/episodes")
OUT = Path(__file__).resolve().parent / "fig_3_2_tick_intervals.png"

# (episode, model, date, colour) — categorical slots 1-3 of the dataviz palette
FLIGHTS = [
    ("g6_wildStalom_default_eval17", "g6_clean_dag_w50", "16.09.2026", "#eb6834"),
    ("g6_wildStalom_default_eval18", "g6_clean_dag_w50", "16.09.2026", "#2a78d6"),
    ("g6_wildStalom_default_eval10", "g6_clean_dag_w30", "16.09.2026", "#1baf7a"),
]
INK, MUTED, GRID = "#1a1a1a", "#555555", "#dddddd"


def intervals_ms(name: str) -> np.ndarray:
    t = []
    with (EP / name / "policy.jsonl").open() as fh:
        for line in fh:
            if line.strip():
                t.append(json.loads(line)["t_capture"])
    return np.diff(np.asarray(t, dtype=float)) * 1000.0


def fmt(v: float, nd: int = 1) -> str:
    return f"{v:.{nd}f}".replace(".", ",")


def main() -> None:
    plt.rcParams.update({
        "font.family": "serif",
        "font.serif": ["Times New Roman", "Liberation Serif", "Tinos", "DejaVu Serif"],
        "font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
        "xtick.color": MUTED, "ytick.color": MUTED,
        "figure.facecolor": "white", "axes.facecolor": "white",
    })
    data = [(n, m, d, c, intervals_ms(n)) for n, m, d, c in FLIGHTS]
    lo = min(x.min() for *_, x in data) * 0.9
    hi = max(x.max() for *_, x in data) * 1.15
    bins = np.logspace(np.log10(lo), np.log10(hi), 70)

    cm = 1 / 2.54
    fig, axes = plt.subplots(3, 1, figsize=(16 * cm, 14 * cm), sharex=True,
                             gridspec_kw={"hspace": 0.38})
    for ax, (name, model, date, col, dt) in zip(axes, data):
        med = float(np.median(dt))
        thr = 10 * med
        n_stall = int((dt > thr).sum())
        hz = len(dt) / (dt.sum() / 1000.0)
        counts, edges = np.histogram(np.clip(dt, lo, None), bins=bins)
        ax.stairs(counts, edges, fill=True, color=col, alpha=0.35, linewidth=0)
        ax.stairs(counts, edges, color=col, linewidth=1.4)
        ax.axvline(thr, color=INK, linestyle=(0, (4, 3)), linewidth=1.0)
        ax.text(thr / 1.04, 0.93, f"10 × медіана = {fmt(thr, 0)} мс",
                transform=ax.get_xaxis_transform(), va="top", ha="right",
                fontsize=8.5, color=INK)
        ax.set_xscale("log"); ax.set_yscale("log")
        ax.set_ylim(0.7, 3e3)
        ax.grid(True, which="major", axis="both", color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        short = name.rsplit("_", 1)[-1]
        label = (f"{short}, {model}: {fmt(hz)} Гц, медіана {fmt(med)} мс, "
                 f"інтервалів понад 10 × медіану — {n_stall}")
        ax.text(0.01, 1.02, label, transform=ax.transAxes, ha="left", va="bottom",
                fontsize=9, color=INK)
        ax.set_ylabel("тактів")
        print(f"{name}: n={len(dt) + 1} hz={hz:.2f} median={med:.2f} ms "
              f"10x={thr:.1f} ms stalls={n_stall} max={dt.max():.1f} ms")

    ticks = [5, 10, 20, 30, 50, 100, 200, 300, 500]
    ax = axes[-1]
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.xaxis.set_major_formatter(FixedFormatter([str(t) for t in ticks]))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlim(lo, hi)
    ax.set_xlabel("інтервал між сусідніми тактами циклу керування, мс (логарифмічна шкала)")
    fig.text(0.005, 0.5, "кількість інтервалів (логарифмічна шкала)", rotation=90,
             va="center", ha="left", fontsize=9, color=MUTED)
    for a in axes:
        a.set_ylabel("")
    fig.subplots_adjust(left=0.09, right=0.98, top=0.95, bottom=0.09)
    fig.savefig(OUT, dpi=300, facecolor="white")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
