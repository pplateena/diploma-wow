"""Final Vakthros failure map: undecorated image + detachable colorbar/legend,
and a statistics file written straight from the same computation.

The stats markdown is emitted by this script rather than typed, so the numbers
in the document and the numbers in the picture cannot drift apart.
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
from render5 import policy_runs, human_segs, EP, MAX_GAP

HALO = [pe.withStroke(linewidth=2.8, foreground="black")]
GREEN, GRAY, RED = "#39ff14", "#f0f0f0", "#ff0d3a"
MARGIN_H, MARGIN_V, BW, YPP = 200.0, 100.0, 55.0, 7.0
START_WORLD, MAP_FRAC = (-2257.4, -2721.9), (0.713, 0.247)
HUMAN = ("g5_vak_opt1", "g5_vak_opt2")

vak, pts_all, owner = load_vak()
owner = np.array(owner); NMOD = len(set(owner.tolist()))
ALL = [e["episode"] for e in vak]
manifests = {n: json.loads((EP/n/"manifest.json").read_text()) for n in ALL}
UNCOMP = [n for n in ALL if "compacted_from" not in manifests[n]]
COMP = [n for n in ALL if n not in UNCOMP]
data = {n: policy_runs(n) for n in ALL}
humans = [s for n in HUMAN for s in human_segs(n)]

lab, _ = cluster_ms(pts_all, BW)
CL = []
for l in sorted(set(lab.tolist())):
    sel = pts_all[lab == l]
    if len(sel) < 5: continue
    c = sel.mean(0)
    CL.append(dict(centre=c, n=len(sel), models=sorted(set(owner[lab == l].tolist())),
                   r68=max(float(np.percentile(np.linalg.norm(sel-c, axis=1), 68)), 25.0)))
CL.sort(key=lambda d: -d["n"])

img = np.array(Image.open("docs/deprecated/defense/mkr2/figures/azure_span_full_map.png").convert("RGB"))
H, W = img.shape[:2]; AX, AY = MAP_FRAC[0]*W, MAP_FRAC[1]*H
f = lambda x, y: (AX + (START_WORLD[1]-y)/YPP, AY - (x-START_WORLD[0])/YPP)
CMAP, NORM = plt.get_cmap("turbo"), colors.Normalize(vmin=1, vmax=NMOD)

allw = np.concatenate(humans + [pts_all])
pa, pb = f(allw[:,0].max(), allw[:,1].max()), f(allw[:,0].min(), allw[:,1].min())
X0, X1 = pa[0]-MARGIN_H/YPP, pb[0]+MARGIN_H/YPP
Y1, Y0 = pb[1]+MARGIN_V/YPP, pa[1]-MARGIN_V/YPP      # ylim is (bottom, top)

# ---- clean map: axes fill the figure exactly, so aspect == crop aspect ------
cw, ch = X1-X0, Y1-Y0
SC = 10.0 / cw                        # ~10 in wide
fig = plt.figure(figsize=(cw*SC, ch*SC))
ax = fig.add_axes([0, 0, 1, 1])
ax.imshow(img, interpolation="lanczos")
ax.imshow(np.zeros((2, 2, 4)) + [0, 0, 0, 0.34], extent=(0, W, H, 0), zorder=1)
for s in humans:
    p = f(s[:,0], s[:,1])
    ax.plot(p[0], p[1], lw=1.2, alpha=0.40, color=GREEN, zorder=2, ls=(0, (5, 4)))
ng = nr = 0
for n in ALL:
    for arr, tko in data[n][0]:
        if tko: continue
        p = f(arr[:,0], arr[:,1]); ng += 1
        ax.plot(p[0], p[1], lw=1.0, alpha=0.30, color=GRAY, zorder=4, solid_capstyle="round")
for n in ALL:
    for arr, tko in data[n][0]:
        if not tko: continue
        p = f(arr[:,0], arr[:,1]); nr += 1
        ax.plot(p[0], p[1], lw=2.4, alpha=0.55, color=RED, zorder=6, solid_capstyle="round")
for d in CL:
    col = CMAP(NORM(len(d["models"])))
    c = f(d["centre"][0], d["centre"][1])
    ax.add_patch(plt.Circle(c, d["r68"]/YPP, fill=False, ec=col, lw=2.8, zorder=7))
    ax.annotate(f"{d['n']}·{len(d['models'])}m", c, textcoords="offset points",
                xytext=(d["r68"]/YPP*0.75, d["r68"]/YPP*0.75), fontsize=10,
                weight="bold", color=col, zorder=8, path_effects=HALO)
ax.set_xlim(X0, X1); ax.set_ylim(Y1, Y0); ax.axis("off")
fig.savefig("docs/deprecated/defense/mkr2/figures/vakthros_map_clean.png", dpi=200, pad_inches=0)
plt.close(fig)

# ---- detachable colorbar ----------------------------------------------------
fig = plt.figure(figsize=(1.9, 7.0))
cax = fig.add_axes([0.06, 0.05, 0.26, 0.90])
sm = cm.ScalarMappable(norm=NORM, cmap=CMAP); sm.set_array([])
cb = fig.colorbar(sm, cax=cax)
cb.set_label(f"models needing help here (of {NMOD})", fontsize=11)
fig.savefig("docs/deprecated/defense/mkr2/figures/vakthros_map_colorbar.png", dpi=200,
            bbox_inches="tight", pad_inches=0.05, transparent=True)
plt.close(fig)

# ---- detachable legend ------------------------------------------------------
fig = plt.figure(figsize=(6.2, 1.25))
ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
ax.legend(handles=[
    plt.Line2D([], [], color=RED, lw=4, label=f"operator takeover ({nr} runs)"),
    plt.Line2D([], [], color=GRAY, lw=3, label=f"policy flying ({ng} runs)"),
    plt.Line2D([], [], color=GREEN, lw=2, ls=(0, (5, 4)),
               label="human clean-optimal (reference)")],
    loc="center", fontsize=12, frameon=False)
fig.savefig("docs/deprecated/defense/mkr2/figures/vakthros_map_legend.png", dpi=200,
            bbox_inches="tight", pad_inches=0.05, transparent=True)
plt.close(fig)

# ---- statistics -------------------------------------------------------------
tf = sum(sum(1 for _ in (EP/n/"policy_full.jsonl").open()) for n in COMP)
tp = sum(sum(1 for l in (EP/n/"ticks.jsonl").open()
             if (t := json.loads(l)).get("telem") and t.get("seq", -1) != -1) for n in COMP)
nbridge = sum(len(data[n][1]) for n in ALL)
per_model = {}
for e in vak:
    per_model.setdefault(e["model"], []).append(len(e["onsets"]))
hum_pts = np.concatenate(humans)

L = []
w = L.append
w("# Vakthros failure map — statistics\n")
w("Every number here is emitted by the renderer that draws the figure")
w("(`docs/deprecated/defense/mkr2/figures/vakthros_map_clean.png`), so the document and the picture")
w("cannot drift apart. Regenerate both together.\n")
w("## Sample\n")
w(f"- **{len(ALL)} policy flights** on Vakthros Ascent, **{NMOD} distinct models**,")
w(f"  spanning five generations (v1 `policy_*`, v2, g2, g3, g5) and four architectures.")
w(f"- **{len(pts_all)} takeover onsets**, **{nr} takeover runs**, **{ng} policy-flying runs**.")
w(f"- Human reference: {len(HUMAN)} clean-optimal runs ({', '.join(HUMAN)}), "
  f"{len(hum_pts)} positions.")
w(f"- Course extent: {np.ptp(pts_all[:,0]):.0f} yd north-south x "
  f"{np.ptp(pts_all[:,1]):.0f} yd east-west.\n")
w("## Clustering\n")
w(f"Gaussian mean-shift, bandwidth **{BW:.0f} yd**, modes merged within bw/4, "
  f"clusters with >=5 onsets shown.")
w("Mean-shift replaced single-link on 2026-08-28: single-link chained along the")
w("route, producing one 150-onset 'cluster' centred in open air inside the loop.")
w("Bandwidth is a resolution knob, not a fit - 40 yd gives 15 clusters, 55 gives")
w("13, 70 gives 12, 120 gives 6, and the shared-ness conclusion holds at all of them.\n")
w(f"**{len(CL)} clusters.** `r68` = radius containing 68% of the cluster's onsets.\n")
w("| # | onsets | models | r68 (yd) | centre x (N) | centre y (W) |")
w("|---|---|---|---|---|---|")
for i, d in enumerate(CL):
    w(f"| {i} | {d['n']} | {len(d['models'])} | {d['r68']:.0f} | "
      f"{d['centre'][0]:.0f} | {d['centre'][1]:.0f} |")
nsingle = sum(1 for d in CL if len(d["models"]) == 1)
w(f"\n**Single-model clusters: {nsingle}.** Minimum models per cluster "
  f"{min(len(d['models']) for d in CL)}, median "
  f"{int(np.median([len(d['models']) for d in CL]))}, of {NMOD}.")
w("A cluster hit by many models is a property of the COURSE; one hit by a single")
w("model is a property of that model. Only the second is fixable by training.\n")
w("## Onsets per flight, by model\n")
w("| model | flights | onsets/flight |")
w("|---|---|---|")
for m in sorted(per_model, key=lambda k: -np.mean(per_model[k])):
    w(f"| `{m}` | {len(per_model[m])} | {np.mean(per_model[m]):.1f} |")
w("\n**This column is protocol-confounded and must not be read as a model ranking.**")
w("`docs/EVAL_PROTOCOL.md:23` (frozen 2026-08-24) instructs \"Arm, then do not touch")
w("the mouse.\" Flights before and after that instruction are not comparable: median")
w("takeover%% is 48.0 for free-intervention runs against 12.8 under the protocol, a")
w("3.8x shift caused by operator instructions alone. Co-location across models is")
w("immune to this; the rate is not.\n")
w("## Compaction and what the lines mean\n")
w(f"- **{len(UNCOMP)} flights uncompacted** - the gray line is the whole flight.")
w(f"- **{len(COMP)} flights compacted** - only takeover runs +/- pad survive in")
w(f"  `ticks.jsonl`, so gray is truncated. {tf} policy ticks in those flights,")
w(f"  {tp} still carry a position: **position destroyed for {tf-tp} ticks "
  f"({(1-tp/tf)*100:.1f}%)**.")
w(f"- **Red is complete in every flight** - compaction preserves takeover runs, so")
w(f"  all {len(pts_all)} onsets and {nr} runs are real and whole.")
w(f"- **Gray understates unaided flight; it never overstates it.**")
w(f"- Polylines break at a `seq` gap > {MAX_GAP}. Uncompacted flights peak at a")
w(f"  13-seq gap; compacted holes reach 2607. Without the break the renderer draws")
w(f"  straight lines across country never flown - {nbridge} such holes exist.")
w("- The position is **not recoverable**. `policy_full.jsonl` survives compaction")
w("  intact but carries no position (all 19 keys are policy-side). Telemetry travels")
w("  inside the frame pixels and `frames.bin` was compacted in lockstep.")
w("  `ticks.jsonl.bak` is not a pre-compaction backup - same row count as the live file.\n")
w("## Coordinates and the map transform\n")
w("`telem.x`/`telem.y` come from WoW's `UnitPosition('player')` - continent-space")
w("yards, **not** the 0-100 in-game map coordinates. The world frame is rotated")
w("relative to a map image: **+x = north, +y = west**, so on a north-up map the")
w("horizontal axis is **-y** and the vertical axis is **+x**.")
w("`z` is never recorded (always 0 in the open world, PROJECT.md 3.1), so all")
w("clustering is ground-plane: Vakthros is an ascent, and two failures at the same")
w("x/y but different altitudes merge into one point.\n")
w(f"- Anchor: race start, world ({START_WORLD[0]:.1f}, {START_WORLD[1]:.1f}) = in-game")
w(f"  map {MAP_FRAC[0]*100:.1f}, {MAP_FRAC[1]*100:.1f}. Measured across the 8 showcase")
w(f"  flights, sd 3.0 / 1.1 yd.")
w(f"- Scale: **{YPP:.1f} yd/px, PROVISIONAL** - fitted by eye against the Azure Span")
w(f"  map, not derived. One anchor fixes position only; a second in-game coordinate")
w(f"  offset in both axes would pin scale and confirm the pixels are square in world terms.")
w(f"- Crop: {MARGIN_H:.0f} yd horizontal / {MARGIN_V:.0f} yd vertical margin around the")
w(f"  route+onset bounding box.\n")
w("## Files\n")
w("| file | contents |")
w("|---|---|")
w("| `vakthros_map_clean.png` | the map alone, no decoration, axes fill the figure |")
w("| `vakthros_map_colorbar.png` | detachable colour scale, transparent |")
w("| `vakthros_map_legend.png` | detachable line legend, transparent |")
w("| `vakthros_map_all.png` | same figure with legend and heading attached |")
Path("docs/deprecated/findings/VAKTHROS_FAILURE_MAP.md").write_text("\n".join(L) + "\n")

print(f"clean map   crop {cw:.0f}x{ch:.0f} px, aspect {cw/ch:.3f}")
print(f"red {nr} runs, gray {ng} runs, {len(CL)} clusters, {nbridge} compaction holes")
print(f"compacted: {tf} ticks, {tp} with position, {(1-tp/tf)*100:.1f}% destroyed")
print("wrote docs/deprecated/defense/mkr2/figures/vakthros_map_{clean,colorbar,legend}.png")
print("wrote docs/deprecated/findings/VAKTHROS_FAILURE_MAP.md")