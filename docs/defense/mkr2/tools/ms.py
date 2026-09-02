import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, "scripts")
from takeover_map import load_episode, _cluster

def mean_shift(P, bw, iters=400, tol=1e-4):
    """Gaussian mean-shift. Returns a mode per point. No chaining: each point
    climbs the density surface to a local maximum instead of linking neighbours."""
    X = P.astype(float).copy()
    for _ in range(iters):
        d2 = ((X[:, None, :] - P[None, :, :]) ** 2).sum(-1)
        w = np.exp(-d2 / (2.0 * bw * bw))
        Xn = (w @ P) / w.sum(1, keepdims=True)
        if np.abs(Xn - X).max() < tol:
            X = Xn; break
        X = Xn
    return X

def cluster_ms(P, bw):
    modes = mean_shift(P, bw)
    lab = _cluster(modes, bw / 4.0)          # merge coincident modes
    return np.array(lab), modes

def load_vak():
    names = [d.name for d in Path("data/episodes").iterdir() if (d/"policy.jsonl").exists()]
    eps = [e for e in (load_episode(Path("data/episodes")/n) for n in sorted(names)) if e]
    for e, l in zip(eps, _cluster(np.array([e["centroid"] for e in eps]), 600.0)):
        e["course"] = l
    vc = next(x["course"] for x in eps if x["episode"] == "eval_show_g5big_vak")
    vak = [e for e in eps if e["course"] == vc]
    pts = np.concatenate([e["onsets"] for e in vak])
    owner = [e["model"] for e in vak for _ in range(len(e["onsets"]))]
    return vak, pts, owner

if __name__ == "__main__":
    vak, pts, owner = load_vak()
    nmod = len(set(owner))
    print(f"{len(pts)} onsets, {len(vak)} flights, {nmod} models\n")
    for bw in [40, 55, 70, 85, 100, 120]:
        lab, _ = cluster_ms(pts, bw)
        sizes = {l: int((lab == l).sum()) for l in set(lab.tolist())}
        keep = {l: n for l, n in sizes.items() if n >= 5}
        spread = []
        for l in keep:
            sel = pts[lab == l]
            spread.append(np.linalg.norm(sel - sel.mean(0), axis=1).max())
        cov = sum(keep.values()) / len(pts) * 100
        big = sorted(keep.values(), reverse=True)[:6]
        print(f"bw={bw:4.0f}  {len(sizes):3d} clusters ({len(keep):2d} with >=5)  "
              f"cover {cov:4.0f}%  max_radius {max(spread):5.0f} yd  "
              f"largest {big}")