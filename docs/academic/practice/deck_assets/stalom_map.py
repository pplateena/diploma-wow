#!/usr/bin/env python3
"""Wild Preserve Slalom failure map — the mkr2 Vakthros figure, rebuilt for the
holdout course, with the hand-marked checkpoints drawn on and the projection
fitted to known race pins instead of assumed.

Same picture as `docs/deprecated/defense/mkr2/tools/render5.py`: policy-flown
segments grey, operator segments red, human reference dashed green, mean-shift
clusters circled and coloured by how many models needed help there.

**The projection is fitted, and that matters.** mkr2 assumed `x` north, `y`
west and 7.0 yd/px, which is also what `docs/METRICS.md` §7 states. Fitting an
affine map to three in-game race pins in The Waking Shores (UiMapID 2022) gives
the opposite orientation — world `x` runs screen-left and world `y` runs
screen-up — at roughly 8.2-9.0 yd/px. The pins are the `worldmap:2022:X:Y`
waypoints published for each race, where X and Y are the map fraction x 10000.

Anchors pair a world position with its map fraction. Defaults are the three
Waking Shores races this project has recordings for; the world side of each is
the first in-race tick, or checkpoint 0 for the course with a marked route, so
each carries a few tens of yards of slop. Pass --anchor to override or extend.

    .venv/bin/python docs/academic/practice/deck_assets/stalom_map.py \
        --out stalom_map.png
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
GREEN, GRAY, RED, RING = '#1FA855', '#f0f0f0', '#ff0d3a', '#ffd166'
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
    A, bx, by = [], [], []
    for wx, wy, fx, fy in a.anchor:
        A.append([wx, wy, 1.0]); bx.append(fx * W); by.append(fy * H)
    A = np.array(A, float)
    cx, *_ = np.linalg.lstsq(A, np.array(bx, float), rcond=None)
    cy, *_ = np.linalg.lstsq(A, np.array(by, float), rcond=None)
    f = lambda x, y: (cx[0] * np.asarray(x) + cx[1] * np.asarray(y) + cx[2],
                      cy[0] * np.asarray(x) + cy[1] * np.asarray(y) + cy[2])
    ypp = 2.0 / (np.hypot(cx[0], cy[0]) + np.hypot(cx[1], cy[1]))
    print(f'  projection fitted on {len(a.anchor)} anchors, {ypp:.2f} yd/px')

    CMAP = plt.get_cmap('turbo')
    NORM = colors.Normalize(vmin=1, vmax=NMOD)
    fig, ax = plt.subplots(figsize=(a.width, a.width * 0.86))

    # Terrain is context, not data. In `clean` it goes greyscale so the only
    # colour left on the figure is the finding.
    if a.grey:
        ax.imshow(img.mean(axis=2), cmap='gray', interpolation='lanczos',
                  vmin=0, vmax=255)
        wash = [1, 1, 1, a.dim]
    else:
        ax.imshow(img, interpolation='lanczos')
        wash = [0, 0, 0, a.dim]
    ax.imshow(np.zeros((2, 2, 4)) + wash, extent=(0, W, H, 0), zorder=1)

    ng = nr = 0
    if a.style == 'paths':
        for n in evals:
            for arr, tko in runs[n]:
                q = f(arr[:, 0], arr[:, 1])
                if tko:
                    nr += 1
                    ax.plot(*q, lw=2.2, alpha=.50, color=RED, zorder=6,
                            solid_capstyle='round')
                else:
                    ng += 1
                    ax.plot(*q, lw=0.9, alpha=.22, color=GRAY, zorder=4,
                            solid_capstyle='round')

    # failure zones as filled discs — a region, not a ring
    for d in CL:
        col = CMAP(NORM(d['models']))
        c = f(d['centre'][0], d['centre'][1])
        r = d['r68'] / ypp
        ax.add_patch(plt.Circle(c, r, facecolor=col, alpha=.16, ec='none', zorder=5))
        ax.add_patch(plt.Circle(c, r, fill=False, ec=col, lw=2.2, alpha=.95, zorder=6))
        ax.annotate(f"{d['n']}·{d['models']}м", (c[0], c[1] - r),
                    textcoords='offset points', xytext=(0, 9), ha='center',
                    fontsize=11, weight='bold', color=col, zorder=13,
                    bbox=dict(boxstyle='round,pad=0.25', fc='white', ec=col,
                              lw=1.0, alpha=.92))

    # every intervention, at the point where control passed to the operator.
    # Off by default: the cluster discs already say where, and 263 dots put the
    # clutter straight back.
    if a.dots:
        opx, opy = f(pts[:, 0], pts[:, 1])
        ax.scatter(opx, opy, s=a.dot, color=RED, alpha=.60, linewidths=.4,
                   edgecolors='white', zorder=7)

    # the reference run sits ON TOP: it is the spine the rest is read against
    for seg in human_segs(a.reference):
        q = f(seg[:, 0], seg[:, 1])
        ax.plot(*q, lw=4.8, color='black', alpha=.40, zorder=8, solid_capstyle='round')
        ax.plot(*q, lw=2.4, color=GREEN, alpha=.85, zorder=9, ls=(0, (7, 4)),
                dash_capstyle='round')

    # checkpoints: filled, numbered, above everything
    rx = np.array([r[0] for r in rings]); ry = np.array([r[1] for r in rings])
    px, py = f(rx, ry)
    ax.scatter(px, py, s=104, color=RING, edgecolors='white', linewidths=1.6, zorder=10)
    for i, (u, v) in enumerate(zip(px, py)):
        ax.annotate(str(i), (u, v), ha='center', va='center', fontsize=7.5,
                    weight='bold', color='#3A2A00', zorder=11)

    allw = np.concatenate([pts, np.array(rings)])
    pa, pb = f(allw[:, 0].max(), allw[:, 1].max()), f(allw[:, 0].min(), allw[:, 1].min())
    ax.set_xlim(pa[0] - a.margin / ypp, pb[0] + a.margin / ypp)
    ax.set_ylim(pb[1] + a.margin / ypp, pa[1] - a.margin / ypp)
    ax.axis('off')

    if a.colorbar:
        sm = cm.ScalarMappable(norm=NORM, cmap=CMAP); sm.set_array([])
        fig.colorbar(sm, ax=ax, shrink=.6, pad=.015,
                     label=f'моделей, яким тут була потрібна допомога (макс. {NMOD})')
    if a.legend:
        hs = [plt.Line2D([], [], color=GREEN, lw=2.6, ls=(0, (7, 4)), alpha=.85,
                         label='еталонний заїзд людини'),
              plt.Line2D([], [], marker='o', ls='', mfc=RING, mec='white', mew=1.2,
                         ms=10, label=f'контрольні точки ({len(rings)})')]
        if a.dots:
            hs.insert(1, plt.Line2D([], [], marker='o', ls='', mfc=RED, mec='white',
                                    mew=.6, ms=8,
                                    label=f'подія втручання оператора ({len(pts)})'))
        if a.style == 'paths':
            hs.insert(1, plt.Line2D([], [], color=RED, lw=3,
                                    label=f'керує оператор ({nr} відрізків)'))
            hs.insert(2, plt.Line2D([], [], color=GRAY, lw=2,
                                    label=f'керує політика ({ng} відрізків)'))
        # the policy line is near-white, so the legend goes dark or it vanishes
        dark = not a.grey
        leg = ax.legend(handles=hs, loc='lower left', fontsize=11,
                        framealpha=.82 if dark else .92,
                        facecolor='#14171C' if dark else 'white',
                        labelcolor='white' if dark else 'black')
        leg.get_frame().set_edgecolor('#4A525C' if dark else '#C8CFD6')

    fig.savefig(a.out, dpi=a.dpi, bbox_inches='tight', pad_inches=.02)
    print(f'{a.out}: {len(pts)} onsets, {len(evals)} flights, {NMOD} models, '
          f'{len(CL)} clusters, {len(rings)} rings')


#: (world x, world y, map fraction x, map fraction y) for The Waking Shores.
#: Map fractions are the published `worldmap:2022:X:Y` race pins (X, Y are the
#: fraction x 10000). The world side is the first in-race tick of that course's
#: clean-optimal recording, except Wild Preserve Slalom which uses checkpoint 0
#: of its marked route.
#:
#: Fitted on all five these give an almost exactly axis-aligned similarity:
#: world x runs screen-left, world y runs screen-up, 7.94 yd/px isotropic to
#: within 1%. In-sample residuals are 7-13 yd and leave-one-out error is 16-32
#: yd, median 27 -- against ~1900 yd for the x=north/y=west convention that
#: `docs/METRICS.md` §7 and the mkr2 tools assume.
WAKING_SHORES_ANCHORS = [
    (927.4, 829.1, 0.4702, 0.8558),     # Wild Preserve Slalom, checkpoint 0
    (-397.2, 1607.0, 0.6330, 0.7090),   # Ruby Lifeshrine Loop
    (-359.4, 1425.1, 0.6280, 0.7400),   # Flashfrost Flyover
    (1309.8, 1785.1, 0.4195, 0.6730),    # Emberflow Flight
    (2800.7, 892.0, 0.2327, 0.8430),     # Apex Canopy River Run
]


def anchor(s):
    v = [float(t) for t in s.split(',')]
    if len(v) != 4:
        raise argparse.ArgumentTypeError('need worldx,worldy,fracx,fracy')
    return v


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--anchor', type=anchor, action='append', default=None,
                    metavar='WX,WY,FX,FY',
                    help='world position paired with its map fraction; repeatable')
    ap.add_argument('--image', default=str(HERE / 'zone_waking_shores.webp'))
    ap.add_argument('--route', default='data/courses_routes/wild_preserve_stalom/'
                                       'default/g6_wildStalom_default_opt1.json')
    ap.add_argument('--reference', default='g6_wildStalom_default_opt1')
    ap.add_argument('--prefix', default='g6_wildStalom_default')
    ap.add_argument('--bandwidth', type=float, default=55.0)
    ap.add_argument('--min-hits', type=int, default=5)
    ap.add_argument('--margin', type=float, default=150.0)
    ap.add_argument('--style', choices=('paths', 'clean'), default='paths',
                    help='paths: draw every flown segment; clean: route and '
                         'failure zones only')
    ap.add_argument('--grey', action='store_true',
                    help='desaturate the map so the only colour is the finding')
    ap.add_argument('--dots', action='store_true',
                    help='also scatter every intervention onset')
    ap.add_argument('--dot', type=float, default=34.0)
    ap.add_argument('--dim', type=float, default=0.40)
    ap.add_argument('--width', type=float, default=14.0)
    ap.add_argument('--dpi', type=int, default=150)
    ap.add_argument('--no-colorbar', dest='colorbar', action='store_false')
    ap.add_argument('--no-legend', dest='legend', action='store_false')
    ap.add_argument('--out', default='stalom_map.png')
    args = ap.parse_args()
    if not args.anchor:
        args.anchor = WAKING_SHORES_ANCHORS
    if len(args.anchor) < 3:
        sys.exit('need at least three anchors to fit the projection')
    main(args)
