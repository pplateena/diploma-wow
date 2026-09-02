"""Vakthros failure map, three gray-source variants for comparison.

  all          gray from all 33 flights; compacted ones contribute only the
               +/-pad stubs around each takeover (truncated but real)
  uncompacted  gray from the 8 flights whose tick stream is complete; every
               line continuous, nothing truncated
  interp       as `all`, plus straight bridges across compaction holes, drawn
               dotted. THOSE BRIDGES ARE INFERRED, NOT FLOWN - 73.7% of the
               position data in the compacted flights was destroyed and cannot
               be recovered from any source (policy_full.jsonl carries no
               position; frames.bin was compacted in lockstep and telemetry
               lives in the frame pixels).

Red (takeover) is complete in every variant: compaction preserves takeover runs.
"""
import json, sys
from pathlib import Path
import numpy as np, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib import cm, colors
from PIL import Image
sys.path.insert(0, "scripts"); sys.path.insert(0, str(Path(__file__).parent))
from ms import cluster_ms, load_vak

EP, MAX_GAP = Path("data/episodes"), 30
HALO = [pe.withStroke(linewidth=2.8, foreground="black")]
GREEN, GRAY, RED, BRIDGE = "#39ff14", "#f0f0f0", "#ff0d3a", "#7fd4ff"

def _pos(name):
    p = {}
    for line in (EP/name/"ticks.jsonl").open():
        t = json.loads(line)
        if t.get("telem") and t.get("seq", -1) != -1:
            p[t["seq"]] = (t["telem"]["x"], t["telem"]["y"])
    return p

def policy_runs(name):
    pos = _pos(name)
    rows = []
    for line in (EP/name/"policy.jsonl").open():
        r = json.loads(line)
        q = pos.get(r.get("seq", -1))
        if q is not None:
            rows.append((r["seq"], q, bool(r.get("takeover"))))
    runs, bridges, cur, flag, prev = [], [], [], None, None
    for sq, q, tko in rows:
        bs = flag is not None and tko != flag
        bg = prev is not None and abs(sq - prev) > MAX_GAP
        if (bs or bg) and cur:
            runs.append((np.array(cur), flag))
            if bg:
                bridges.append(np.array([cur[-1], q]))
            cur = [] if bg else [cur[-1]]
        cur.append(q); flag = tko; prev = sq
    if cur: runs.append((np.array(cur), flag))
    return [(a, f) for a, f in runs if len(a) >= 2], bridges

def human_segs(name):
    seq_xy = []
    for line in (EP/name/"ticks.jsonl").open():
        t = json.loads(line)
        if t.get("telem") and t.get("seq", -1) != -1:
            seq_xy.append((t["seq"], t["telem"]["x"], t["telem"]["y"]))
    out, cur, prev = [], [], None
    for sq, x, y in seq_xy:
        if prev is not None and abs(sq - prev) > MAX_GAP and cur:
            out.append(np.array(cur)); cur = []
        cur.append((x, y)); prev = sq
    if cur: out.append(np.array(cur))
    return [s for s in out if len(s) >= 2]

MODE = sys.argv[1] if len(sys.argv) > 1 else "all"
MARGIN_H, MARGIN_V, BW, YPP = 200.0, 100.0, 55.0, 7.0

vak, pts_all, owner = load_vak()
owner = np.array(owner); NMOD = len(set(owner.tolist()))
ALL = [e["episode"] for e in vak]
UNCOMP = [n for n in ALL
          if "compacted_from" not in json.loads((EP/n/"manifest.json").read_text())]
data = {n: policy_runs(n) for n in ALL}
humans = [s for n in ("g5_vak_opt1", "g5_vak_opt2") for s in human_segs(n)]

lab, _ = cluster_ms(pts_all, BW)
CL = []
for l in sorted(set(lab.tolist())):
    sel = pts_all[lab == l]
    if len(sel) < 5: continue
    c = sel.mean(0)
    CL.append(dict(centre=c, n=len(sel), models=len(set(owner[lab == l].tolist())),
                   r68=max(float(np.percentile(np.linalg.norm(sel-c, axis=1), 68)), 25.0)))
CL.sort(key=lambda d: -d["n"])

START_WORLD, MAP_FRAC = (-2257.4, -2721.9), (0.713, 0.247)
img = np.array(Image.open("docs/deprecated/defense/mkr2/figures/azure_span_full_map.png").convert("RGB"))
H, W = img.shape[:2]; AX, AY = MAP_FRAC[0]*W, MAP_FRAC[1]*H
f = lambda x, y: (AX + (START_WORLD[1]-y)/YPP, AY - (x-START_WORLD[0])/YPP)
CMAP, NORM = plt.get_cmap("turbo"), colors.Normalize(vmin=1, vmax=NMOD)

fig, ax = plt.subplots(figsize=(16, 14))
ax.imshow(img, interpolation="lanczos")
ax.imshow(np.zeros((2, 2, 4)) + [0, 0, 0, 0.34], extent=(0, W, H, 0), zorder=1)
for s in humans:
    p = f(s[:,0], s[:,1])
    ax.plot(p[0], p[1], lw=1.2, alpha=0.40, color=GREEN, zorder=2, ls=(0, (5, 4)))

gray_src = UNCOMP if MODE == "uncompacted" else ALL
ng = nb = nr = 0
if MODE == "interp":
    for n in ALL:
        for br in data[n][1]:
            p = f(br[:,0], br[:,1]); nb += 1
            ax.plot(p[0], p[1], lw=0.8, alpha=0.30, color=BRIDGE, zorder=3, ls=(0, (2, 3)))
for n in gray_src:
    for arr, tko in data[n][0]:
        if tko: continue
        p = f(arr[:,0], arr[:,1]); ng += 1
        ax.plot(p[0], p[1], lw=1.0 if MODE != "uncompacted" else 1.6,
                alpha=0.30 if MODE != "uncompacted" else 0.50,
                color=GRAY, zorder=4, solid_capstyle="round")
for n in ALL:
    for arr, tko in data[n][0]:
        if not tko: continue
        p = f(arr[:,0], arr[:,1]); nr += 1
        ax.plot(p[0], p[1], lw=2.4, alpha=0.55, color=RED, zorder=6, solid_capstyle="round")
for d in CL:
    col = CMAP(NORM(d["models"]))
    c = f(d["centre"][0], d["centre"][1])
    ax.add_patch(plt.Circle(c, d["r68"]/YPP, fill=False, ec=col, lw=2.8, zorder=7))
    ax.annotate(f"{d['n']}·{d['models']}m", c, textcoords="offset points",
                xytext=(d["r68"]/YPP*0.75, d["r68"]/YPP*0.75), fontsize=10,
                weight="bold", color=col, zorder=8, path_effects=HALO)

allw = np.concatenate(humans + [pts_all])
pa, pb = f(allw[:,0].max(), allw[:,1].max()), f(allw[:,0].min(), allw[:,1].min())
ax.set_xlim(pa[0]-MARGIN_H/YPP, pb[0]+MARGIN_H/YPP)
ax.set_ylim(pb[1]+MARGIN_V/YPP, pa[1]-MARGIN_V/YPP); ax.axis("off")
sm = cm.ScalarMappable(norm=NORM, cmap=CMAP); sm.set_array([])
fig.colorbar(sm, ax=ax, shrink=0.6, pad=0.015, label=f"models needing help here (of {NMOD})")
hs = [plt.Line2D([], [], color=RED, lw=4, label=f"operator takeover ({nr} runs, all 33 flights)"),
      plt.Line2D([], [], color=GRAY, lw=3,
                 label=f"policy flying ({ng} runs, {len(gray_src)} flights)")]
if MODE == "interp":
    hs.append(plt.Line2D([], [], color=BRIDGE, lw=2, ls=(0, (2, 3)),
                         label=f"INFERRED bridge across compaction hole ({nb}) - not flown"))
hs.append(plt.Line2D([], [], color=GREEN, lw=2, ls=(0, (5, 4)),
                     label="human clean-optimal (reference)"))
ax.legend(handles=hs, loc="lower left", fontsize=10, framealpha=0.85)
sub = {"all": "gray = all 33 flights (compacted ones truncated to takeover +/- pad)",
       "uncompacted": "gray = 8 uncompacted flights only, every line complete",
       "interp": "gray = all 33 + INFERRED straight bridges across compaction holes"}[MODE]
ax.set_title(f"Where the policy needs a human on Vakthros Ascent   [{MODE}]\n{sub}",
             fontsize=13)
out = f"docs/deprecated/defense/mkr2/figures/vakthros_map_{MODE}.png"
fig.savefig(out, dpi=150, bbox_inches="tight")
print(f"{MODE:12s} -> {out}   red {nr} runs, gray {ng} runs, bridges {nb}")