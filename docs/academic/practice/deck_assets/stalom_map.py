#!/usr/bin/env python3
"""Wild Preserve Stalom failure map — the mkr2 Vakthros figure, rebuilt for the
holdout course and with the hand-marked checkpoints drawn on.

Follows the convention the mkr2 tools established
(`docs/deprecated/defense/mkr2/tools/render5.py`, archived and unmaintained):
a full-zone map screenshot, `YPP` yards per pixel, and the course pinned by the
world coordinates of its first checkpoint against a map fraction.

    f(x, y) = (AX + (Y0 - y) / YPP,  AY - (x - X0) / YPP)

with x north and y west, AX/AY the map fraction in pixels. `YPP = 7.0` is the
mkr2 value and carries here: both zone exports are ~1000x665 px.

Unlike mkr2 this reads the hand-marked ring route from `data/courses_routes/`
and draws the 25 checkpoints, so the picture shows the course the flights were
actually scored against rather than one flown line.

    .venv/bin/python docs/academic/practice/deck_assets/stalom_map.py \
        --map-frac 0.42,0.55
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib import cm, colors
from PIL import Image

HERE = Path(__file__).resolve().parent
EP = Path('data/episodes')
HALO = [pe.withStroke(linewidth=2.8, foreground='black')]
GREEN, GRAY, RED, RING = '#39ff14', '#f0f0f0', '#ff0d3a', '#ffd166'
MAX_GAP = 30


# ── episode readers (shape borrowed from mkr2 render5) ───────────────────
def _pos(name):
    out = {}
    for line in (EP / name / 'ticks.jsonl').open():
        if not line.strip():
            continue
        t = json.loads(line)
        if t.get('telem') and t.get('seq', -1) != -1:
            out[t['seq']] = (t['telem']['x'], t['telem']['y'])
    return out


def policy_runs(name):
    """[(path, is_takeover)] split at every takeover boundary and seq gap."""
    pos = _pos(name)
    rows = []
    for line in (EP / name / 'policy.jsonl').open():
        if not line.strip():
            continue
        r = json.loads(line)
        q = pos.get(r.get('seq', -1))
        if q is not None:
            rows.append((r['seq'], q, bool(r.get('takeover'))))
    runs, cur, flag, prev = [], [], None, None
    for sq, q, tko in rows:
        boundary = flag is not None and tko != flag
        gap = prev is not None and abs(sq - prev) > MAX_GAP
        if (boundary or gap) and cur:
            runs.append((np.array(cur), flag))
            cur = [] if gap else [cur[-1]]
        cur.append(q); flag = tko; prev = sq
    if cur:
        runs.append((np.array(cur), flag))
    return [(a, f) for a, f in runs if len(a) >= 2]


def onsets_of(name):
    """world positions where control passed to the operator."""
    pos = _pos(name)
    out, prev = [], None
    for line in (EP / name / 'policy.jsonl').open():
        if not line.strip():
            continue
        r = json.loads(line)
        tko = bool(r.get('takeover'))
        q = pos.get(r.get('seq', -1))
        if tko and prev is False and q is not None:
            out.append(q)
        prev = tko
    return out


def human_segs(name):
    seq_xy = []
    for line in (EP / name / 'ticks.jsonl').open():
        if not line.strip():
            continue
        t = json.loads(line)
        if t.get('telem') and t.get('seq', -1) != -1:
            seq_xy.append((t['seq'], t['telem']['x'], t['telem']['y']))
    out, cur, prev = [], [], None
    for sq, x, y in seq_xy:
        if prev is not None and abs(sq - prev) > MAX_GAP and cur:
            out.append(np.array(cur)); cur = []
        cur.append((x, y)); prev = sq
    if cur:
        out.append(np.array(cur))
    return [s for s in out if len(s) >= 2]


def cluster_ms(pts, bw, iters=120):
    P = np.asarray(pts, float)
    modes = []
    for p in P:
        m = p.copy()
        for _ in range(iters):
            w = np.exp(-((P - m) ** 2).sum(1) / (2 * bw * bw))
            nm = (P * w[:, None]).sum(0) / w.sum()
            if np.hypot(*(nm - m)) < 1e-3:
                m = nm; break
            m = nm
        modes.append(m)
    modes = np.array(modes)
    lab, centres = np.full(len(P), -1), []
    for i, m in enumerate(modes):
        for j, c in enumerate(centres):
            if np.hypot(*(m - c)) < bw / 4:
                lab[i] = j; break
        else:
            lab[i] = len(centres); centres.append(m)
    return lab


# ── figure ───────────────────────────────────────────────────────────────
def main(a):
    route = json.loads(Path(a.route).read_text())
    rings = [(r['x'], r['y']) for r in route['rings']]
    X0, Y0 = rings[0]

    evals = sorted(d.name for d in EP.iterdir()
                   if d.name.startswith(a.prefix) and '_eval' in d.name
                   and (d / 'policy.jsonl').exists())
    runs = {n: policy_runs(n) for n in evals}
    models = {n: (json.loads((EP / n / 'manifest.json').read_text()).get('policy') or '?')
              for n in evals}
    pts, owner = [], []
    for n in evals:
        o = onsets_of(n)
        pts += o; owner += [models[n]] * len(o)
    pts = np.array(pts); owner = np.array(owner)
    NMOD = len(set(owner.tolist()))

    lab = cluster_ms(pts, a.bandwidth)
    CL = []
    for l in sorted(set(lab.tolist())):
        sel = pts[lab == l]
        if len(sel) < a.min_hits:
            continue
        c = sel.mean(0)
        CL.append(dict(centre=c, n=len(sel),
                       models=len(set(owner[lab == l].tolist())),
                       r68=max(float(np.percentile(np.linalg.norm(sel - c, axis=1), 68)), 25.0)))
    CL.sort(key=lambda d: -d['n'])

    img = np.array(Image.open(a.image).convert('RGB'))
    H, W = img.shape[:2]
    AX, AY = a.map_frac[0] * W, a.map_frac[1] * H
    f = lambda x, y: (AX + (Y0 - np.asarray(y)) / a.ypp,
                      AY - (np.asarray(x) - X0) / a.ypp)

    CMAP = plt.get_cmap('turbo')
    NORM = colors.Normalize(vmin=1, vmax=NMOD)
    fig, ax = plt.subplots(figsize=(a.width, a.width * 0.86))
    ax.imshow(img, interpolation='lanczos')
    ax.imshow(np.zeros((2, 2, 4)) + [0, 0, 0, a.dim], extent=(0, W, H, 0), zorder=1)

    for s in human_segs(a.reference):
        p = f(s[:, 0], s[:, 1])
        ax.plot(*p, lw=1.4, alpha=.55, color=GREEN, zorder=2, ls=(0, (5, 4)))
    ng = nr = 0
    for n in evals:
        for arr, tko in runs[n]:
            p = f(arr[:, 0], arr[:, 1])
            if tko:
                nr += 1
                ax.plot(*p, lw=2.4, alpha=.55, color=RED, zorder=6, solid_capstyle='round')
            else:
                ng += 1
                ax.plot(*p, lw=1.0, alpha=.30, color=GRAY, zorder=4, solid_capstyle='round')

    rx = np.array([r[0] for r in rings]); ry = np.array([r[1] for r in rings])
    px, py = f(rx, ry)
    ax.scatter(px, py, s=54, facecolors='none', edgecolors=RING, linewidths=2.0, zorder=9)
    for i, (a_, b_) in enumerate(zip(px, py)):
        ax.annotate(str(i), (a_, b_), textcoords='offset points', xytext=(6, 5),
                    fontsize=8, weight='bold', color=RING, zorder=10, path_effects=HALO)

    for d in CL:
        col = CMAP(NORM(d['models']))
        c = f(d['centre'][0], d['centre'][1])
        ax.add_patch(plt.Circle(c, d['r68'] / a.ypp, fill=False, ec=col, lw=2.8, zorder=7))
        ax.annotate(f"{d['n']}·{d['models']}м", c, textcoords='offset points',
                    xytext=(d['r68'] / a.ypp * .75, d['r68'] / a.ypp * .75),
                    fontsize=10, weight='bold', color=col, zorder=8, path_effects=HALO)

    allw = np.concatenate([pts, np.array(rings)])
    pa, pb = f(allw[:, 0].max(), allw[:, 1].max()), f(allw[:, 0].min(), allw[:, 1].min())
    ax.set_xlim(pa[0] - a.margin / a.ypp, pb[0] + a.margin / a.ypp)
    ax.set_ylim(pb[1] + a.margin / a.ypp, pa[1] - a.margin / a.ypp)
    ax.axis('off')

    if a.colorbar:
        sm = cm.ScalarMappable(norm=NORM, cmap=CMAP); sm.set_array([])
        fig.colorbar(sm, ax=ax, shrink=.6, pad=.015,
                     label=f'моделей, яким тут була потрібна допомога (макс. {NMOD})')
    if a.legend:
        hs = [plt.Line2D([], [], color=RED, lw=4, label=f'керує оператор ({nr} відрізків)'),
              plt.Line2D([], [], color=GRAY, lw=3, label=f'керує політика ({ng} відрізків)'),
              plt.Line2D([], [], color=GREEN, lw=2, ls=(0, (5, 4)), label='еталонний заїзд людини'),
              plt.Line2D([], [], marker='o', ls='', mfc='none', mec=RING, mew=2,
                         label=f'контрольні точки ({len(rings)})')]
        ax.legend(handles=hs, loc='lower left', fontsize=10, framealpha=.85)

    fig.savefig(a.out, dpi=a.dpi, bbox_inches='tight', pad_inches=.02)
    print(f'{a.out}: {len(pts)} onsets, {len(evals)} flights, {NMOD} models, '
          f'{len(CL)} clusters, {len(rings)} rings')


def frac(s):
    v = [float(t) for t in s.split(',')]
    if len(v) != 2:
        raise argparse.ArgumentTypeError('need fx,fy in 0..1')
    return v


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--map-frac', type=frac, required=True,
                    help='where the FIRST checkpoint sits on the map, as a fraction')
    ap.add_argument('--image', default=str(HERE / 'zone_waking_shores.webp'))
    ap.add_argument('--route', default='data/courses_routes/wild_preserve_stalom/'
                                       'default/g6_wildStalom_default_opt1.json')
    ap.add_argument('--reference', default='g6_wildStalom_default_opt1')
    ap.add_argument('--prefix', default='g6_wildStalom_default')
    ap.add_argument('--ypp', type=float, default=7.0)
    ap.add_argument('--bandwidth', type=float, default=55.0)
    ap.add_argument('--min-hits', type=int, default=5)
    ap.add_argument('--margin', type=float, default=150.0)
    ap.add_argument('--dim', type=float, default=0.34)
    ap.add_argument('--width', type=float, default=14.0)
    ap.add_argument('--dpi', type=int, default=150)
    ap.add_argument('--no-colorbar', dest='colorbar', action='store_false')
    ap.add_argument('--no-legend', dest='legend', action='store_false')
    ap.add_argument('--out', default='stalom_map.png')
    main(ap.parse_args())
