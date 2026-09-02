import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import cm, colors
NMOD = 21
CMAP, NORM = plt.get_cmap("turbo"), colors.Normalize(vmin=1, vmax=NMOD)
fig = plt.figure(figsize=(8.0, 1.25))
cax = fig.add_axes([0.04, 0.42, 0.92, 0.30])
sm = cm.ScalarMappable(norm=NORM, cmap=CMAP); sm.set_array([])
cb = fig.colorbar(sm, cax=cax, orientation="horizontal")
cb.set_label(f"models needing help here (of {NMOD})", fontsize=12)
cb.set_ticks(list(range(1, NMOD + 1, 2)))
out = "docs/defense/mkr2/figures/vakthros_map_colorbar.png"
fig.savefig(out, dpi=200, bbox_inches="tight", pad_inches=0.05, transparent=True)
from PIL import Image
print("wrote", out, Image.open(out).size)