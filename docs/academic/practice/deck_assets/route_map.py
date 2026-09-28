# -*- coding: utf-8 -*-
"""Route-and-failure map for a course, drawn over the in-game zone map.

World coordinates from `UnitPosition` are continent coordinates in which
**x grows north and y grows west** (`docs/METRICS.md` §7 writes cluster centres
as `x=N, y=W`). On a north-up map image that means

    px = px0 - s * (y - y0)        west is left
    py = py0 - s * (x - x0)        north is up

with one scale `s` in pixels per yard. Two anchors — a world point whose pixel
position on the image is known — determine `s` and the offsets by least squares.

    --anchor 927.4,829.1,620,430  --anchor 1617.7,1138.3,470,250

Run with --grid to write a calibration copy of the map with a pixel grid, so
the anchors can simply be read off it.
"""
from __future__ import annotations
import argparse, json, math, os, sys
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Circle
import matplotlib.image as mpimg

INK, GREEN, MUTED = '#13233B', '#0F6E56', '#76828F'
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = 'data/episodes'


# ── data ─────────────────────────────────────────────────────────────────
def ticks(ep):
    for line in open(f'{ROOT}/{ep}/ticks.jsonl'):
        if line.strip():
            try:
                yield json.loads(line)
            except ValueError:
                continue


def reference_route(ep):
    xs, ys = [], []
    for r in ticks(ep):
        t = r.get('telem') or {}
        if t.get('in_race') and isinstance(t.get('x'), (int, float)):
            xs.append(t['x']); ys.append(t['y'])
    return np.array(xs), np.array(ys)


def onsets(course_prefix):
    """(x, y, model) at every transition into operator control."""
    out = []
    for ep in sorted(os.listdir(ROOT)):
        if not ep.startswith(course_prefix) or '_eval' not in ep:
            continue
        man = json.load(open(f'{ROOT}/{ep}/manifest.json'))
        model = man.get('policy') or '?'
        prev = None
        for r in ticks(ep):
            t = r.get('telem') or {}; a = r.get('action') or {}
            s = a.get('source')
            if (t.get('in_race') and s == 'human' and prev != 'human'
                    and isinstance(t.get('x'), (int, float))):
                out.append((t['x'], t['y'], model))
            prev = s
    return out


def mean_shift(pts, bw=55.0, iters=120, merge=None):
    """Gaussian mean shift, as `takeover_map.py` does it — no sklearn here."""
    P = np.asarray(pts, float)
    if not len(P):
        return []
    merge = bw / 4 if merge is None else merge
    modes = []
    for p in P:
        m = p.copy()
        for _ in range(iters):
            d2 = ((P - m) ** 2).sum(1)
            w = np.exp(-d2 / (2 * bw * bw))
            nm = (P * w[:, None]).sum(0) / w.sum()
            if np.hypot(*(nm - m)) < 1e-3:
                m = nm; break
            m = nm
        modes.append(m)
    modes = np.array(modes)
    centres, labels = [], np.full(len(P), -1)
    for i, m in enumerate(modes):
        for j, c in enumerate(centres):
            if np.hypot(*(m - c)) < merge:
                labels[i] = j; break
        else:
            labels[i] = len(centres); centres.append(m)
    return np.array(centres), labels


# ── projection ───────────────────────────────────────────────────────────
class Projection:
    """world (x=N, y=W) -> image pixels, north up, west left."""

    def __init__(self, anchors):
        A, b = [], []
        for wx, wy, px, py in anchors:
            A.append([-wy, 1, 0]); b.append(px)
            A.append([-wx, 0, 1]); b.append(py)
        sol, *_ = np.linalg.lstsq(np.array(A, float), np.array(b, float), rcond=None)
        self.s, self.cx, self.cy = sol
        if self.s <= 0:
            raise SystemExit('anchors give a non-positive scale — check the order '
                             'of the world coordinates (x is north, y is west)')

    def __call__(self, wx, wy):
        return -self.s * np.asarray(wy) + self.cx, -self.s * np.asarray(wx) + self.cy

    @property
    def px_per_yard(self):
        return self.s


def write_grid(img_path, out_path, step=100):
    img = mpimg.imread(img_path)
    h, w = img.shape[:2]
    fig, ax = plt.subplots(figsize=(w / 100, h / 100), dpi=150)
    ax.imshow(img)
    for x in range(0, w, step):
        ax.axvline(x, color='#00E5FF', lw=.7, alpha=.75)
        ax.text(x + 3, 14, str(x), color='#00E5FF', fontsize=7, fontweight='bold')
    for y in range(0, h, step):
        ax.axhline(y, color='#00E5FF', lw=.7, alpha=.75)
        ax.text(3, y + 12, str(y), color='#00E5FF', fontsize=7, fontweight='bold')
    ax.set_xlim(0, w); ax.set_ylim(h, 0); ax.axis('off')
    fig.savefig(out_path, dpi=150, bbox_inches='tight', pad_inches=0)
    plt.close(fig)
    print('grid written:', out_path, f'({w}x{h} px)')


# ── figure ───────────────────────────────────────────────────────────────
def draw(args):
    proj = Projection(args.anchor)
    img = mpimg.imread(args.image)
    H, Wd = img.shape[:2]

    rx, ry = reference_route(args.reference)
    ons = onsets(args.prefix)
    opx, opy = proj(np.array([o[0] for o in ons]), np.array([o[1] for o in ons]))
    rpx, rpy = proj(rx, ry)

    centres, labels = mean_shift([(o[0], o[1]) for o in ons], bw=args.bandwidth)
    models = [o[2] for o in ons]
    n_models = len(set(models))
    stats = []
    for k, c in enumerate(centres):
        idx = np.where(labels == k)[0]
        mset = {models[i] for i in idx}
        r68 = np.percentile(
            [math.hypot(ons[i][0] - c[0], ons[i][1] - c[1]) for i in idx], 68) if len(idx) > 1 else 40
        stats.append(dict(n=len(idx), models=len(mset), r68=max(r68, 35),
                          px=proj(c[0], c[1])))
    stats.sort(key=lambda s: -s['n'])

    pad = args.pad * proj.px_per_yard
    x0, x1 = min(rpx.min(), opx.min()) - pad, max(rpx.max(), opx.max()) + pad
    y0, y1 = min(rpy.min(), opy.min()) - pad, max(rpy.max(), opy.max()) + pad
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(Wd, x1), min(H, y1)

    fig, ax = plt.subplots(figsize=(args.width, args.width * (y1 - y0) / (x1 - x0)))
    ax.imshow(img)
    ax.plot(rpx, rpy, '-', lw=2.4, color='#FFFFFF', alpha=.55, zorder=2)
    ax.plot(rpx, rpy, '--', lw=1.8, color=GREEN, zorder=3,
            label='еталонний заїзд людини')
    ax.scatter(opx, opy, s=26, color='#FF3B30', alpha=.75, edgecolors='none',
               zorder=4, label=f'події втручання оператора ({len(ons)})')

    cmap = plt.get_cmap('turbo')
    for st in stats:
        if st['n'] < args.min_hits:
            continue
        frac = (st['models'] - 1) / max(n_models - 1, 1)
        col = cmap(.15 + .8 * frac)
        ax.add_patch(Circle(st['px'], st['r68'] * proj.px_per_yard, fill=False,
                            lw=2.6, ec=col, zorder=5))
        ax.text(st['px'][0], st['px'][1] - st['r68'] * proj.px_per_yard - 7,
                f"{st['n']}·{st['models']}м", color=col, fontsize=9,
                fontweight='bold', ha='center', zorder=6,
                path_effects=None)

    ax.set_xlim(x0, x1); ax.set_ylim(y1, y0); ax.axis('off')
    leg = ax.legend(frameon=True, fontsize=11, loc='upper left', framealpha=.88)
    leg.get_frame().set_edgecolor('#DDE2E8')
    fig.savefig(args.out, dpi=args.dpi, bbox_inches='tight', pad_inches=.02,
                facecolor='white')
    plt.close(fig)
    print(f'{args.out}: {len(ons)} onsets, {n_models} models, '
          f'{len([s for s in stats if s["n"] >= args.min_hits])} clusters, '
          f'{proj.px_per_yard:.3f} px/yard')


def anchor(s):
    p = [float(v) for v in s.split(',')]
    if len(p) != 4:
        raise argparse.ArgumentTypeError('need worldx,worldy,px,py')
    return p


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--image', default=os.path.join(HERE, 'zone_waking_shores.webp'))
    ap.add_argument('--prefix', default='g6_wildStalom_default')
    ap.add_argument('--reference', default='g6_wildStalom_default_opt1')
    ap.add_argument('--anchor', type=anchor, action='append', default=[])
    ap.add_argument('--bandwidth', type=float, default=55.0)
    ap.add_argument('--min-hits', type=int, default=4)
    ap.add_argument('--pad', type=float, default=120.0, help='yards of margin')
    ap.add_argument('--width', type=float, default=9.0)
    ap.add_argument('--dpi', type=int, default=190)
    ap.add_argument('--out', default='map_route.png')
    ap.add_argument('--grid', metavar='PATH', default=None,
                    help='write a pixel-grid copy of the map and exit')
    a = ap.parse_args()
    if a.grid:
        write_grid(a.image, a.grid); sys.exit(0)
    if len(a.anchor) < 2:
        sys.exit('need two --anchor worldx,worldy,px,py pairs; '
                 'run with --grid to read pixel positions off the map')
    draw(a)
