"""Figures for the MKR thesis (docs/academic/thesis/).

One function per figure; run `python make_figures.py` for all of them or
`python make_figures.py 2_2 2_5` for a subset. PNGs land next to this file,
named fig_<chapter>_<n>_<slug>.png, 16 cm wide at 300 dpi.

Diagrams are drawn in millimetre coordinates: each axes spans the figure
exactly, 1 data unit = 1 mm at final size, so a 9 pt label is ~3.2 mm tall.
Facts drawn here are the code's, not the chapter text's -- see FIGURES.md
for what was checked against which file.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle, Polygon  # noqa: E402

OUT = Path(__file__).resolve().parent
DPI = 300
WIDTH_MM = 160.0
MM = 1 / 25.4

SERIF = "Liberation Serif"   # metric-compatible with Times New Roman
MONO = "Liberation Mono"     # metric-compatible with Courier New
FS = 9.5                     # base size, pt, at final print size
FS_MONO = 9.0

INK = "#000000"
GREY = "#555555"
LIGHT = "#d9d9d9"
FILL = "#f2f2f2"
ACCENT = "#1f5a96"           # the one accent colour: the method's own contribution
ACCENT_FILL = "#e3ecf6"

plt.rcParams.update({
    "font.family": SERIF,
    "font.size": FS,
    "mathtext.fontset": "custom",
    "mathtext.rm": SERIF,
    "mathtext.it": f"{SERIF}:italic",
    "mathtext.bf": f"{SERIF}:bold",
    "axes.linewidth": 0.6,
    "lines.linewidth": 0.9,
    "savefig.facecolor": "white",
})


# --------------------------------------------------------------- helpers ----

def canvas(height_mm: float, width_mm: float = WIDTH_MM):
    fig = plt.figure(figsize=(width_mm * MM, height_mm * MM), dpi=DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width_mm)
    ax.set_ylim(0, height_mm)
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax


def save(fig, name: str) -> Path:
    path = OUT / name
    fig.savefig(path, dpi=DPI, facecolor="white")
    plt.close(fig)
    print("wrote", path)
    return path


def box(ax, x, y, w, h, lines=(), *, fc="white", ec=INK, lw=0.8, ls="-",
        round_=0.8, z=2):
    """Box with (x, y) = lower-left. `lines` = [(text, kind), ...] centred,
    kind in {'serif', 'mono', 'bold', 'italic', 'small'}; a bare string is serif."""
    p = FancyBboxPatch((x, y), w, h, boxstyle=f"round,pad=0,rounding_size={round_}",
                       fc=fc, ec=ec, lw=lw, ls=ls, zorder=z)
    ax.add_patch(p)
    stack(ax, x + w / 2, y + h / 2, lines, z=z + 1)
    return p


LINE_H = {"serif": 3.9, "bold": 3.9, "italic": 3.9, "mono": 3.7, "small": 3.4, "math": 4.4}


def stack(ax, cx, cy, lines, *, z=3, ha="center", color=INK):
    lines = [(l, "serif") if isinstance(l, str) else l for l in lines]
    total = sum(LINE_H[k] for _, k in lines)
    y = cy + total / 2
    for text, kind in lines:
        y -= LINE_H[kind] / 2
        txt(ax, cx, y, text, kind, z=z, ha=ha, color=color)
        y -= LINE_H[kind] / 2


def txt(ax, x, y, text, kind="serif", *, ha="center", va="center", z=3, color=INK,
        rotation=0, size=None):
    kw = dict(ha=ha, va=va, zorder=z, color=color, rotation=rotation)
    if kind == "mono":
        kw.update(family=MONO, size=size or FS_MONO)
    elif kind == "bold":
        kw.update(size=size or FS, weight="bold")
    elif kind == "italic":
        kw.update(size=size or FS, style="italic")
    elif kind == "small":
        kw.update(size=size or FS - 0.5)
    elif kind == "math":
        kw.update(size=size or FS + 0.5)
    else:
        kw.update(size=size or FS)
    return ax.text(x, y, text, **kw)


def arrow(ax, p, q, *, color=INK, lw=0.8, ls="-", head=True, z=1, rad=0.0,
          shrinkA=0, shrinkB=0, style=None):
    style = style or ("-|>,head_length=1.6,head_width=0.8" if head else "-")
    a = FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=1.6 * 2.2,
                        color=color, lw=lw, ls=ls, zorder=z,
                        connectionstyle=f"arc3,rad={rad}",
                        shrinkA=shrinkA, shrinkB=shrinkB)
    ax.add_patch(a)
    return a


def poly_arrow(ax, pts, *, color=INK, lw=0.8, ls="-", head=True, z=1):
    """Orthogonal connector through `pts`; arrow head on the last segment."""
    xs, ys = zip(*pts)
    ax.plot(xs[:-1], ys[:-1], color=color, lw=lw, ls=ls, zorder=z,
            solid_capstyle="butt")
    arrow(ax, pts[-2], pts[-1], color=color, lw=lw, ls=ls, head=head, z=z)


# ------------------------------------------------- Рис. 2.2 — pixel strip ----

def fig_2_2():
    from_fields = [  # (name, bits) — src/mountnav/fields.py FIELDS, in order
        ("seq", 16), ("x", 24), ("y", 24), ("facing", 16), ("glide_speed", 12),
        ("ground_speed", 12), ("charges", 8), ("flags", 8), ("race_time", 16),
        ("ring_index", 8), ("game_time", 32)]
    assert sum(b for _, b in from_fields) == 176
    H = 128
    fig, ax = canvas(H)

    # --- A: the frame, strip in its top-left corner; one block enlarged ------
    fx, fw = 4, 44
    fh = fw * 1080 / 1920
    fy = H - 9 - fh
    ax.add_patch(Rectangle((fx, fy), fw, fh, fc=FILL, ec=INK, lw=0.8, zorder=1))
    sw = fw * 264 / 1920 * 2.0     # strip drawn x2 so it is visible at this scale
    ax.add_patch(Rectangle((fx, fy + fh - 1.0), sw, 1.0, fc=INK, lw=0, zorder=2))
    txt(ax, fx + fw / 2, fy + fh / 2 - 1.5, "кадр 1080 × 1920", "serif")
    ax.plot([fx + sw / 2, fx + sw / 2], [fy + fh, fy + fh + 2.2], color=INK, lw=0.5)
    txt(ax, fx + sw / 2 - 1, fy + fh + 3.6, "смуга телеметрії", "small", ha="left")

    stack(ax, 54, fy + fh / 2, [
        ("смуга 264 × 8 пікселів = 33 блоки 8 × 8;", "serif"),
        ("перед записом верхні 8 рядків", "serif"),
        ("відрізаються: кадр 1072 × 1920", "serif"),
    ], ha="left")

    # enlarged block: 8x8 pixels, one nibble per colour channel
    zx, zs = 112, 14
    zy = fy + fh / 2 - zs / 2
    for k in range(9):
        ax.plot([zx + k * zs / 8] * 2, [zy, zy + zs], color=LIGHT, lw=0.4, zorder=2)
        ax.plot([zx, zx + zs], [zy + k * zs / 8] * 2, color=LIGHT, lw=0.4, zorder=2)
    ax.add_patch(Rectangle((zx, zy), zs, zs, fc="none", ec=INK, lw=0.8, zorder=3))
    txt(ax, zx + zs / 2, zy - 2.6, "блок 8 × 8", "small")
    nx = zx + zs + 3
    for k, c in enumerate("RGB"):
        ax.add_patch(Rectangle((nx + k * 7, zy + zs / 2 - 3), 7, 6, fc="white", ec=INK,
                               lw=0.6, zorder=2))
        txt(ax, nx + k * 7 + 3.5, zy + zs / 2, c, "serif")
    txt(ax, nx + 10.5, zy + zs / 2 + 5.4, "4 + 4 + 4 = 12 бітів", "small")
    arrow(ax, (zx + zs + 0.3, zy + zs / 2), (nx - 0.3, zy + zs / 2), lw=0.6)

    # --- B: the 33 blocks ----------------------------------------------------
    bw = 4.3
    x0 = (WIDTH_MM - 33 * bw) / 2
    by = 76
    bh = bw
    for i in range(33):
        if i == 0:
            fc = (1.0, 0.0, 1.0)           # MAGIC = nibbles (15, 0, 15)
        elif 1 <= i <= 16:
            g = (i - 1) / 15               # grey ramp, nominal levels 0..15
            fc = (g, g, g)
        else:
            fc = "white"
        ax.add_patch(Rectangle((x0 + i * bw, by), bw, bh, fc=fc, ec=INK, lw=0.5, zorder=2))
    ax.add_patch(Rectangle((x0 + 17 * bw, by), 15 * bw, bh, fc="none", ec=GREY,
                           lw=0, hatch="////", zorder=2.5, alpha=0.35))
    ax.add_patch(Rectangle((x0 + 32 * bw, by), bw, bh, fc="none", ec=GREY,
                           lw=0, hatch="xxxx", zorder=2.5, alpha=0.35))
    # zoom lines from the enlarged block to a payload block
    for i in (0, 1, 16, 17, 31, 32):
        txt(ax, x0 + (i + 0.5) * bw, by - 2.6, str(i), "small", size=8.5)

    def brace(xa, xb, y):
        ax.plot([xa, xa, xb, xb], [y, y + 1.3, y + 1.3, y], color=INK, lw=0.6, zorder=2)

    top = by + bh + 0.8
    groups = [  # (first, last+1, name, description, ha)
        (0, 1, "MAGIC", "(15, 0, 15)", "left"),
        (1, 17, "CAL × 16", "драбина рівнів 0…15", "center"),
        (17, 32, "PAYLOAD × 15", "", "center"),
        (32, 33, "CHECKSUM", "Σ тетрад mod 4096", "right"),
    ]
    for a, b, name, desc, ha in groups:
        xa, xb = x0 + a * bw, x0 + b * bw
        brace(xa, xb, top)
        tx = {"left": xa, "center": (xa + xb) / 2, "right": xb}[ha]
        txt(ax, tx, top + 4.0, name, "mono", ha=ha)
        txt(ax, tx, top + 8.0, desc, "small", ha=ha)

    # --- C: payload register map ---------------------------------------------
    cy, ch = 28, 25
    cx0, cx1 = 19, WIDTH_MM - 4
    per_bit = (cx1 - cx0) / 180.0
    ry = cy + ch + 0.3
    rh = 3.2
    ax.plot([x0 + 17 * bw, cx0], [by - 4.6, ry + rh + 6.0], color=GREY, lw=0.5,
            ls=(0, (2, 1.5)))
    ax.plot([x0 + 32 * bw, cx1], [by - 4.6, ry + rh + 6.0], color=GREY, lw=0.5,
            ls=(0, (2, 1.5)))

    # block ruler: 15 blocks, each split into its R, G, B nibbles
    for b in range(15):
        bx = cx0 + b * 12 * per_bit
        ax.add_patch(Rectangle((bx, ry), 12 * per_bit, rh, fc="white", ec=INK, lw=0.5,
                               zorder=2))
        for k in (1, 2):
            nxk = bx + k * 4 * per_bit
            ax.plot([nxk, nxk], [ry, ry + rh], color=GREY, lw=0.4, zorder=2)
        txt(ax, bx + 6 * per_bit, ry + rh + 2.4, str(17 + b), "small", size=8.5)
    txt(ax, cx0 - 2.5, ry + rh + 2.4, "блок", "small", ha="right", size=8.5)
    txt(ax, cx0 - 2.5, ry + rh / 2, "R G B", "small", ha="right", size=8.5)

    bit = 0
    for name, bits in from_fields:
        xa = cx0 + bit * per_bit
        w = bits * per_bit
        ax.add_patch(Rectangle((xa, cy), w, ch, fc="white", ec=INK, lw=0.8, zorder=2))
        if len(name) * 1.95 + 1.5 < w:
            txt(ax, xa + w / 2, cy + ch / 2, name, "mono")
        else:
            txt(ax, xa + w / 2, cy + ch / 2, name, "mono", rotation=90)
        txt(ax, xa + w / 2, cy - 3.0, str(bits), "small", size=8.5)
        ax.plot([xa, xa], [cy - 5.4, cy], color=GREY, lw=0.4)
        txt(ax, xa, cy - 7.4, str(bit), "small", size=8.5, color=GREY)
        bit += bits
    xa = cx0 + 176 * per_bit
    ax.add_patch(Rectangle((xa, cy), 4 * per_bit, ch, fc=FILL, ec=INK, lw=0.8, zorder=2,
                           hatch="...."))
    txt(ax, xa + 2 * per_bit, cy - 3.0, "4", "small", size=8.5)
    ax.plot([xa, xa], [cy - 5.4, cy], color=GREY, lw=0.4)
    txt(ax, xa, cy - 7.4, "176", "small", size=8.5, color=GREY)
    txt(ax, cx0 - 2.5, cy - 3.0, "бітів", "small", ha="right", size=8.5)
    txt(ax, cx0 - 2.5, cy - 7.4, "зсув", "small", ha="right", size=8.5, color=GREY)

    stack(ax, WIDTH_MM / 2, 9.5, [
        ("11 полів = 176 бітів = 44 тетради; тетради поля йдуть від старшої до молодшої,", "serif"),
        ("остання, 45-та тетрада навантаження — нульове доповнення.", "serif"),
    ])
    return save(fig, "fig_2_2_telemetry_strip.png")


# ---------------------------------------------- Рис. 2.5 — gate multiplier ----

def fig_2_5():
    alpha, tau = 0.10, 0.30
    fig = plt.figure(figsize=(WIDTH_MM * MM, 78 * MM), dpi=DPI)
    ax = fig.add_axes([0.085, 0.16, 0.89, 0.80])
    t = np.linspace(0, 1.5, 1501)
    m = 1 - (1 - alpha) * np.exp(-t / tau)

    # binary gate for comparison: alpha while the ring is detected on this
    # tick, 1 from the first tick without a detection (one tick ~ 1/43.7 s)
    tick = 1 / 43.7
    ax.step([0, tick, 1.5], [alpha, 1.0, 1.0], where="post", color=GREY, lw=1.0,
            ls=(0, (4, 2)), label="двійковий гейт (той самий α)")
    ax.plot(t, m, color=INK, lw=1.4,
            label=r"ковзний гейт: $m(\Delta\tau) = 1 - 0{,}9\,\exp(-\Delta\tau/0{,}30)$")

    ax.axhline(alpha, color=GREY, lw=0.5, ls=":")
    ax.axhline(1.0, color=GREY, lw=0.5, ls=":")
    ax.text(0.62, alpha - 0.025, r"$\alpha = 0{,}10$", ha="left", va="top", size=FS)

    # marked points
    pts = [(tau * np.log(2), "0,21 с; $m$ = 0,55", (0.30, 0.42)),
           (tau * np.log(100), "1,38 с; $m$ = 0,99", (1.12, 0.80))]
    for x, label, (lx, ly) in pts:
        y = 1 - (1 - alpha) * np.exp(-x / tau)
        ax.plot([x, x], [0, y], color=GREY, lw=0.5, ls=":")
        ax.plot([x], [y], "o", ms=4.2, mfc=ACCENT, mec=ACCENT, zorder=5)
        ax.annotate(label, (x, y), (lx, ly), size=FS, ha="left", va="center",
                    arrowprops=dict(arrowstyle="-", color=GREY, lw=0.5))
    # flicker points used in the text's argument (табл. 2.6)
    for x, (lx, ly), label in [(0.05, (0.095, 0.17), "0,05 с; 0,24"),
                               (0.10, (0.16, 0.29), "0,10 с; 0,36")]:
        y = 1 - (1 - alpha) * np.exp(-x / tau)
        ax.plot([x], [y], "o", ms=3.4, mfc="white", mec=INK, mew=0.8, zorder=5)
        ax.annotate(label, (x, y), (lx, ly), size=FS - 0.5, ha="left", va="center",
                    arrowprops=dict(arrowstyle="-", color=GREY, lw=0.5))

    ax.set_xlim(0, 1.5)
    ax.set_ylim(0, 1.08)
    ax.set_xticks(np.arange(0, 1.51, 0.25))
    ax.set_xticklabels([f"{v:.2f}".replace(".", ",") for v in np.arange(0, 1.51, 0.25)])
    ax.set_yticks([0, 0.1, 0.25, 0.5, 0.75, 1.0])
    ax.set_yticklabels([f"{v:g}".replace(".", ",") for v in [0, 0.1, 0.25, 0.5, 0.75, 1.0]])
    ax.set_xlabel("час від останнього виявлення найсвіжішої з двох контрольних точок Δτ, с")
    ax.set_ylabel("множник гілки зображення $m$")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.tick_params(width=0.6, length=3)
    h, l = ax.get_legend_handles_labels()
    ax.legend(h[::-1], l[::-1], loc="lower right", frameon=False, fontsize=FS,
              bbox_to_anchor=(1.0, 0.16))
    return save(fig, "fig_2_5_gate_multiplier.png")


# ------------------------------------------ Рис. 2.4 — policy architecture ----

def fig_2_4():
    H = 132
    fig, ax = canvas(H)
    A = (6, 54)       # image column  (x, w)
    B = (66, 44)      # vector column
    C = (118, 38)     # gate column
    bh = 11

    def cx(col):
        return col[0] + col[1] / 2

    def lab(x, y, s, ha="left", color=INK, kind="small"):
        txt(ax, x, y, s, kind, ha=ha, color=color)

    # row 1: inputs
    y1 = 114
    box(ax, *A[:1], y1, A[1], bh, [(r"кадр $I_t$, 1072 × 1920", "serif")])
    box(ax, B[0], y1, B[1], bh, [(r"вектор ознак $\tilde{\mathbf{x}}_t$", "serif"),
                                ("18 стовпців (табл. 2.5)", "small")])
    # row 2
    y2 = 96
    box(ax, A[0], y2, A[1], bh, [("зменшення до 144 × 256,", "serif"),
                                ("нормування за ImageNet", "serif")])
    box(ax, C[0], y2, C[1], bh + 2, [("стовпці 14 і 15:", "small"),
                                    ("@cur.recency:0.30", "mono"),
                                    ("@nxt.recency:0.30", "mono")],
        ec=ACCENT)
    # row 3
    y3 = 76
    box(ax, A[0], y3, A[1], bh + 2, [("ResNet18 (ImageNet), заморожена", "serif"),
                                    ("11 176 512 параметрів", "small")], fc=FILL)
    box(ax, B[0], y3, B[1], bh + 2, [("Linear 18 → 64 + ReLU", "serif"),
                                    ("гілка вектора", "small")])
    box(ax, C[0], y3, C[1], bh + 2, [(r"$g_t = \max(r_t^{\,cur},\, r_t^{\,nxt})$", "math")],
        ec=ACCENT)
    # row 4: multiply node + m_t
    y4 = 58
    nx, ny, r = cx(A), y4 + bh / 2, 3.2
    ax.add_patch(plt.Circle((nx, ny), r, fc="white", ec=ACCENT, lw=1.0, zorder=3))
    txt(ax, nx, ny + 0.2, "×", "serif", size=12, color=ACCENT)
    box(ax, C[0], y4, C[1], bh, [(r"$m_t = 1 - 0{,}9\,g_t$", "math")], ec=ACCENT,
        fc=ACCENT_FILL)
    # row 5: concat
    y5 = 38
    cbx, cbw = A[0], B[0] + B[1] - A[0]
    box(ax, cbx, y5, cbw, bh, [("конкатенація: 512 + 64 = 576", "serif")])
    # row 6: head
    y6 = 14
    hw = 46
    hx = [4, 57, 110]
    box(ax, hx[0], y6, hw, bh + 2, [("Linear 576 → 256 + ReLU", "serif"), ("голова", "small")])
    box(ax, hx[1], y6, hw, bh + 2, [("Linear 256 → 16", "serif"), ("голова", "small")])
    box(ax, hx[2], y6, hw, bh + 2, [(r"$\hat{A}_t$: 8 × (Δψ, Δθ)", "math"),
                                   ("план на 8 тактів", "small")])

    # --- edges: image path
    arrow(ax, (cx(A), y1), (cx(A), y2 + bh))
    arrow(ax, (cx(A), y2), (cx(A), y3 + bh + 2))
    arrow(ax, (cx(A), y3), (nx, ny + r))
    lab(cx(A) + 1.5, (y3 + ny + r) / 2, r"$f_{img}(I_t)$, 512")
    arrow(ax, (nx, ny - r), (nx, y5 + bh))
    lab(cx(A) + 1.5, (ny - r + y5 + bh) / 2, r"$m_t \cdot f_{img}(I_t)$, 512")
    # vector path
    arrow(ax, (cx(B), y1), (cx(B), y3 + bh + 2))
    arrow(ax, (cx(B), y3), (cx(B), y5 + bh))
    lab(cx(B) + 1.5, y3 - 4, "64")
    # gate path (accent)
    gy = y1 + bh / 2
    poly_arrow(ax, [(B[0] + B[1], gy), (cx(C), gy), (cx(C), y2 + bh + 2)], color=ACCENT)
    lab(B[0] + B[1] + 1.5, gy + 2.2, "до будь-якого маскування", color=ACCENT)
    arrow(ax, (cx(C), y2), (cx(C), y3 + bh + 2), color=ACCENT)
    arrow(ax, (cx(C), y3), (cx(C), y4 + bh), color=ACCENT)
    poly_arrow(ax, [(C[0], ny), (nx + r, ny)], color=ACCENT, z=1.5)
    # line hop: the vector path passes under the gate line
    ax.add_patch(Rectangle((cx(B) - 1, ny - 1.4), 2, 2.8, fc="white", ec="none", zorder=1.2))
    lab((nx + r + C[0]) / 2, ny + 2.2, r"$m_t \in [0{,}10;\ 1]$", ha="center", color=ACCENT)
    # head
    poly_arrow(ax, [(cbx + cbw / 2, y5), (cbx + cbw / 2, y5 - 6), (hx[0] + hw / 2, y5 - 6),
                    (hx[0] + hw / 2, y6 + bh + 2)])
    lab(cbx + cbw / 2 + 1.5, y5 - 3, "576")
    arrow(ax, (hx[0] + hw, y6 + (bh + 2) / 2), (hx[1], y6 + (bh + 2) / 2))
    lab(hx[0] + hw + 3.5, y6 + bh + 0.6, "256", ha="center")
    arrow(ax, (hx[1] + hw, y6 + (bh + 2) / 2), (hx[2], y6 + (bh + 2) / 2))
    lab(hx[1] + hw + 3.5, y6 + bh + 0.6, "16", ha="center")

    # legend / parameter note
    ax.add_patch(Rectangle((6, 3.2), 5, 3, fc=FILL, ec=INK, lw=0.6))
    lab(12.5, 4.7, "заморожені параметри")
    ax.add_patch(Rectangle((52, 3.2), 5, 3, fc="white", ec=INK, lw=0.6))
    lab(58.5, 4.7, "навчаються: 153 040 параметрів")
    ax.plot([112, 117], [4.7, 4.7], color=ACCENT, lw=1.0)
    lab(118.5, 4.7, "ковзний гейт", color=ACCENT)
    return save(fig, "fig_2_4_policy_architecture.png")


# ---------------------------------------------- Рис. 2.1 — online pipeline ----

def fig_2_1():
    H = 180
    fig, ax = canvas(H)
    L = (9, 34)
    M = (49, 46)
    R = (110, 48)

    def c(col):
        return col[0] + col[1] / 2

    def lab(x, y, s, ha="left", kind="small", color=INK):
        txt(ax, x, y, s, kind, ha=ha, color=color)

    # environment
    ey = 167
    box(ax, 2, ey, 156, 9, [("середовище World of Warcraft; доповнення мовою Lua малює в кадрі піксельну смугу телеметрії", "serif")], fc=FILL)

    # thread bands
    bt, bb = 161, 29
    ax.add_patch(FancyBboxPatch((6.5, bb), 91, bt - bb, boxstyle="round,pad=0,rounding_size=2",
                                fc="#fafafa", ec=GREY, lw=0.6, zorder=0))
    ax.add_patch(FancyBboxPatch((106, bb), 53, bt - bb, boxstyle="round,pad=0,rounding_size=2",
                                fc="#fafafa", ec=GREY, lw=0.6, zorder=0))
    lab(8.5, bt - 3.2, "потік керування — на кожному кадрі", kind="italic")
    lab(108, bt - 3.2, "потік інференсу — безперервно", kind="italic")

    # control thread
    box(ax, M[0], 136, M[1], 15, [("захоплення екрана", "serif"),
                                  ("PipeWire, xdg-desktop-portal", "small"),
                                  ("PortalGrabber", "mono")])
    box(ax, M[0], 116, M[1], 12, [("декодер піксельної смуги", "serif"), ("decode_strip", "mono")])
    box(ax, M[0], 94, M[1], 14, [("слот найсвіжішого кадру", "serif"),
                                 (r"$I_t$, $\mathbf{s}_t$", "math")])
    box(ax, L[0], 94, L[1], 14, [("правило керування", "serif"), ("швидкістю", "serif"),
                                 ("SpeedController", "mono")])
    box(ax, M[0], 58, M[1], 18, [("монітор вводу оператора", "serif"), ("LiveInputMonitor", "mono"),
                                 ("F3 — увімкнення,", "small"), ("ліва кнопка — втручання", "small")])
    box(ax, M[0], 33, M[1], 14, [("виконавець плану", "serif"), ("ChunkExecutor", "mono"),
                                 ("EnsembleExecutor", "mono")])
    box(ax, L[0], 33, L[1], 14, [("актуатор", "serif"), ("UInputActuator", "mono"),
                                 ("evdev / uinput", "small")])
    # inference thread
    box(ax, R[0], 93, R[1], 16, [("детектор контрольних точок", "serif"),
                                 ("perception_v2.Perceiver", "mono"),
                                 ("ring_current, ring_next", "mono")])
    box(ax, R[0], 74, R[1], 13, [("формувач ознак, 18 ознак", "serif"), ("FeatureBuilder", "mono")])
    box(ax, R[0], 50, R[1], 17, [("політика дій", "serif"), ("HybridPolicy", "mono"),
                                 ("гілки зображення й вектора,", "small"),
                                 ("ковзний гейт", "small")], ec=ACCENT, fc=ACCENT_FILL)
    box(ax, R[0], 33, R[1], 12, [("слот плану, місткість 1", "serif"),
                                 ("новий план витісняє старий", "small")])

    # edges — control thread
    arrow(ax, (c(M), ey), (c(M), 151))
    arrow(ax, (c(M), 136), (c(M), 128))
    lab(c(M) + 1.5, 132, "кадр")
    arrow(ax, (c(M), 116), (c(M), 108))
    lab(c(M) + 1.5, 112, r"кадр без смуги, $\mathbf{s}_t$")
    poly_arrow(ax, [(M[0], 122), (c(L), 122), (c(L), 108)])
    lab(c(L) + 1.5, 113, r"$\mathbf{s}_t$", kind="math")
    arrow(ax, (c(L), 94), (c(L), 47))
    stack(ax, c(L) + 1.5, 72, [("здібність", "small"), ("руху", "small")], ha="left")
    arrow(ax, (c(M), 58), (c(M), 47))
    stack(ax, c(M) + 1.5, 52.5, [("дозвіл", "small"), ("подання команд", "small")], ha="left")
    arrow(ax, (M[0], 40), (L[0] + L[1], 40))
    # back to the environment
    poly_arrow(ax, [(L[0], 40), (4.5, 40), (4.5, ey)])
    txt(ax, 2.2, 100, "апаратні події вводу", "small", rotation=90)

    # edges — between threads
    arrow(ax, (M[0] + M[1], 101), (R[0], 101))
    lab(102.5, 103.4, r"$I_t$, $\mathbf{s}_t$", ha="center", kind="math")
    ax.plot([102.5, 102.5], [101, 58.5], color=INK, lw=0.8, zorder=1)
    ax.plot([102.5], [101], "o", ms=2.2, color=INK, zorder=2)
    arrow(ax, (102.5, 80.5), (R[0], 80.5))
    lab(104.0, 82.6, r"$\mathbf{s}_t$", kind="math")
    arrow(ax, (102.5, 58.5), (R[0], 58.5))
    lab(104.0, 60.6, r"$I_t$", kind="math")
    ax.plot([102.5], [80.5], "o", ms=2.2, color=INK, zorder=2)
    arrow(ax, (R[0], 39), (M[0] + M[1], 39))
    lab(102.5, 41.2, r"$\hat{A}_t$", ha="center", kind="math")

    # edges — inference thread
    arrow(ax, (c(R), 93), (c(R), 87))
    lab(c(R) + 1.5, 90.0, r"$\mathbf{d}_t$", kind="math")
    arrow(ax, (c(R), 74), (c(R), 67))
    lab(c(R) + 1.5, 70.5, r"$\tilde{\mathbf{x}}_t$", kind="math")
    arrow(ax, (c(R), 50), (c(R), 45))

    # offline contour (dashed)
    oy, oh = 4, 14
    lab(158, 24.8, "офлайновий контур", ha="right", kind="italic")
    box(ax, 6, oy, 38, oh, [("записувач сесій", "serif"), ("EpisodeWriter", "mono")], ls="--")
    box(ax, 52, oy, 42, oh, [("записані сесії", "serif"), ("кадри, такти, policy.jsonl", "small")],
        ls="--")
    box(ax, 102, oy, 26, oh, [("відтворення", "serif"), ("run_replay", "mono")], ls="--")
    box(ax, 132, oy, 26, oh, [("переглядач", "serif"), ("ViewerApp", "mono")], ls="--")
    arrow(ax, (c(L), 33), (c(L), oy + oh), ls="--")
    lab(c(L) + 1.5, 25, "запис такту")
    arrow(ax, (44, oy + oh / 2), (52, oy + oh / 2), ls="--")
    arrow(ax, (94, oy + oh / 2), (102, oy + oh / 2), ls="--")
    poly_arrow(ax, [(80, oy + oh), (80, 20.5), (145, 20.5), (145, oy + oh)], ls="--")
    return save(fig, "fig_2_1_online_pipeline.png")


# ------------------------------------ Рис. 1.1 — modular vs end-to-end ----

def fig_1_1():
    H = 106
    fig, ax = canvas(H)
    cols = {"img": (3, 24), "perc": (33, 40), "plan": (79, 26), "ctrl": (111, 26),
            "act": (143, 15)}

    def span(a, b):
        x0 = cols[a][0]
        x1 = cols[b][0] + cols[b][1]
        return x0, x1 - x0

    bh = 13

    def row(y, title, accent=False):
        txt(ax, 3, y + bh + 4.0, title, "italic", ha="left",
            color=ACCENT if accent else INK)

    def chain(y, boxes, accent=False):
        prev = None
        for (x, w), lines, kw in boxes:
            box(ax, x, y, w, bh, lines, **kw)
            if prev is not None:
                arrow(ax, (prev, y + bh / 2), (x, y + bh / 2),
                      color=ACCENT if accent and kw.get("ec") == ACCENT else INK)
            prev = x + w

    # modular
    y1 = 82
    row(y1, "модульний підхід")
    chain(y1, [
        (cols["img"], ["зображення"], {}),
        (cols["perc"], ["сприйняття:", ("виявлення воріт,", "small"), ("оцінка стану", "small")], {}),
        (cols["plan"], ["планування"], {}),
        (cols["ctrl"], ["керування"], {}),
        (cols["act"], ["дія"], {}),
    ])
    txt(ax, cols["perc"][0], y1 - 4.0,
        "Swift (Kaufmann та ін., 2023); Deep Drone Racing (Loquercio та ін., 2020)",
        "small", ha="left")

    # the developed method
    y2 = 49
    row(y2, "розроблений метод (MountNav)", accent=True)
    px, pw = span("plan", "ctrl")
    chain(y2, [
        (cols["img"], ["зображення"], {}),
        (cols["perc"], ["виявлення", ("контрольних точок", "serif")],
         {"ec": ACCENT}),
        ((px, pw), ["навчена політика:", ("ознаки зображення + результат", "small"),
                    ("виявлення + телеметрія", "small")],
         {"ec": ACCENT, "fc": ACCENT_FILL}),
        (cols["act"], ["дія"], {}),
    ], accent=True)
    # image features go to the policy directly, below the detector
    ix = cols["img"][0] + cols["img"][1] / 2
    poly_arrow(ax, [(ix, y2), (ix, y2 - 4.5), (px + 8, y2 - 4.5), (px + 8, y2)], color=ACCENT)
    txt(ax, (cols["perc"][0] + cols["perc"][1] / 2), y2 - 2.6, "ознаки зображення", "small",
        color=ACCENT)
    # telemetry from the frame raster
    ty = y2 - 15
    box(ax, px + pw - 44, ty, 44, 8, [("телеметрія з растру кадру", "small")], ec=ACCENT)
    arrow(ax, (px + pw - 22, ty + 8), (px + pw - 22, y2), color=ACCENT)

    # end-to-end
    y3 = 12
    row(y3, "наскрізний підхід")
    ex, ew = span("perc", "ctrl")
    chain(y3, [
        (cols["img"], ["зображення"], {}),
        ((ex, ew), ["нейромережева політика"], {}),
        (cols["act"], ["дія"], {}),
    ])
    txt(ax, ex, y3 - 4.0,
        "ALVINN (Pomerleau, 1988); Bojarski та ін. (2016); DroNet (Loquercio та ін., 2018);",
        "small", ha="left")
    txt(ax, ex, y3 - 7.6, "CS:GO (Pearce, Zhu, 2022); VPT (Baker та ін., 2022)", "small",
        ha="left")
    txt(ax, 158, y1 + bh + 4.0,
        "декомпозиція за оглядом Hanover та ін. (2024)", "small", ha="right", color=GREY)
    return save(fig, "fig_1_1_modular_vs_end_to_end.png")


# ------------------------------------------- Рис. 1.2 — problem statement ----

def fig_1_2():
    from matplotlib.patches import Ellipse
    H = 100
    fig, ax = canvas(H)
    # frame I_t with the strip and two rings
    fx, fy, fw = 4, 48, 58
    fh = fw * 1080 / 1920
    ax.add_patch(Rectangle((fx, fy), fw, fh, fc=FILL, ec=INK, lw=0.8, zorder=1))
    ax.add_patch(Rectangle((fx, fy + fh - 1.2), 9, 1.2, fc=INK, lw=0, zorder=2))
    ax.add_patch(Ellipse((fx + 22, fy + 15), 9, 11, fc="none", ec=INK, lw=1.6, zorder=2))
    ax.add_patch(Rectangle((fx + 16.5, fy + 8.7), 11, 12.6, fc="none", ec=ACCENT, lw=0.8,
                           ls="--", zorder=3))
    ax.add_patch(Ellipse((fx + 42, fy + 20), 4, 5, fc="none", ec=GREY, lw=1.1, zorder=2))
    ax.add_patch(Rectangle((fx + 39.5, fy + 17), 5, 6, fc="none", ec=GREY, lw=0.6,
                           ls="--", zorder=3))
    txt(ax, fx + 22, fy + 5.2, "поточна", "small")
    txt(ax, fx + 42, fy + 13.6, "наступна", "small")
    txt(ax, fx + fw / 2, fy - 3.6, r"кадр $I_t$", "math")
    txt(ax, fx + 6.5, 91.5, "смуга телеметрії", "small", ha="left")

    # two processing branches
    bx, bw, bh = 74, 36, 12
    box(ax, bx, 76, bw, bh, ["декодування смуги"])
    box(ax, bx, 50, bw, bh, ["детектор"])
    ax.plot([fx + 4.5, fx + 4.5], [fy + fh, 95], color=INK, lw=0.8)
    poly_arrow(ax, [(fx + 4.5, 95), (bx + bw / 2, 95), (bx + bw / 2, 76 + bh)])
    arrow(ax, (fx + fw, 56), (bx, 56))

    # policy
    px, pw, py, ph = 124, 32, 46, 42
    box(ax, px, py, pw, ph, [(r"політика $\pi$", "math")], ec=ACCENT, fc=ACCENT_FILL)
    arrow(ax, (bx + bw, 82), (px, 82))
    txt(ax, (bx + bw + px) / 2, 84.6, r"$\mathbf{s}_t$", "math")
    arrow(ax, (bx + bw, 56), (px, 56))
    txt(ax, (bx + bw + px) / 2, 58.8, r"$\mathbf{d}_t,\ v_t$", "math")
    arrow(ax, (fx + fw, 69), (px, 69))
    txt(ax, (bx + bw + px) / 2, 71.4, r"$I_t$", "math")

    # the plan: H = 8 steps
    cw, cy = 5.5, 30
    c0 = px + pw - 8 * cw
    arrow(ax, (px + pw / 2, py), (px + pw / 2, cy + 6))
    for k in range(8):
        ax.add_patch(Rectangle((c0 + k * cw, cy), cw, 6, fc="white", ec=INK, lw=0.6, zorder=2))
        txt(ax, c0 + (k + 0.5) * cw, cy + 3, str(k + 1), "small", size=8.5)
    txt(ax, px + pw, cy - 3.6, r"план $\hat{\mathbf{A}}_t$ на $H = 8$ кроків:", "math", ha="right")
    txt(ax, px + pw, cy - 8.6,
        r"$(\Delta\hat{\psi}_{t+k},\ \Delta\hat{\theta}_{t+k}),\ k = 1,\ldots,H$",
        "math", ha="right")

    # time axis of v_t
    ty0, tx0, tx1 = 16, 12, 100
    ax.annotate("", (tx1 + 4, ty0), (tx0, ty0),
                arrowprops=dict(arrowstyle="-|>,head_length=0.5,head_width=0.25", lw=0.6,
                                color=INK))
    txt(ax, tx1 + 5, ty0 - 2.6, r"$t$", "math")
    txt(ax, tx0 - 1.5, ty0, "0", "small", ha="right")
    txt(ax, tx0 - 1.5, ty0 + 8, "1", "small", ha="right")
    txt(ax, tx0 - 5.5, ty0 + 4, r"$v_t$", "math", ha="right")
    g0, g1 = 40, 70
    sig = [(tx0, 1), (g0, 1), (g0, 0), (g1, 0), (g1, 1), (tx1, 1)]
    ax.plot([p[0] for p in sig], [ty0 + 8 * p[1] for p in sig], color=INK, lw=1.2)
    ax.add_patch(Rectangle((g0, ty0), g1 - g0, 8, fc=ACCENT_FILL, ec="none", zorder=0))
    txt(ax, (g0 + g1) / 2, ty0 + 4, r"$v_t = 0$", "math", color=ACCENT)
    txt(ax, (tx0 + g0) / 2, ty0 + 10.8, r"$v_t = 1$", "math")
    txt(ax, (g1 + tx1) / 2, ty0 + 10.8, r"$v_t = 1$", "math")
    txt(ax, (g0 + g1) / 2, ty0 + 11.2, "ціль за рельєфом", "small", color=ACCENT)
    txt(ax, (g0 + g1) / 2, ty0 - 5.0,
        "умова задачі: такі проміжки мають ненульову тривалість;", "small", color=ACCENT)
    txt(ax, (g0 + g1) / 2, ty0 - 9.2,
        r"критерій (1.2) усереднює похибку за тактами з $v_t = 0$", "small", color=ACCENT)
    return save(fig, "fig_1_2_problem_statement.png")


# --------------------------------------------- Рис. 3.1 — class diagram ----

CH = 6.4          # class box height, name only
MCH = 1.905       # mono char advance at 9 pt, mm


class Cls:
    def __init__(self, ax, x, y, name, *, w=None, stereo=None, methods=(), fc="white",
                 ec=INK, size=FS_MONO, ls="-"):
        self.w = w or len(name) * MCH * size / FS_MONO + 4
        h = CH + (3.4 if stereo else 0) + (len(methods) * 3.5 + 1.4 if methods else 0)
        self.x, self.y, self.h = x, y, h          # (x, y) = lower-left
        ax.add_patch(Rectangle((x, y), self.w, h, fc=fc, ec=ec, lw=0.7, ls=ls, zorder=3))
        top = y + h
        if stereo:
            txt(ax, x + self.w / 2, top - 2.4, stereo, "small", size=8.5, z=4)
            top -= 3.4
        txt(ax, x + self.w / 2, top - CH / 2, name, "mono", size=size, z=4)
        if methods:
            sy = top - CH
            ax.plot([x, x + self.w], [sy, sy], color=ec, lw=0.5, zorder=4)
            for i, m in enumerate(methods):
                txt(ax, x + 1.5, sy - 2.5 - i * 3.5, m, "mono", ha="left", size=8.5, z=4)

    # anchors
    @property
    def t(self):
        return (self.x + self.w / 2, self.y + self.h)

    @property
    def b(self):
        return (self.x + self.w / 2, self.y)

    @property
    def l(self):
        return (self.x, self.y + self.h / 2)

    @property
    def r(self):
        return (self.x + self.w, self.y + self.h / 2)


def _head(ax, p, q, kind, color=INK):
    """Marker at q, pointing from p to q."""
    v = np.array(q, float) - np.array(p, float)
    v /= np.linalg.norm(v)
    n = np.array([-v[1], v[0]])
    q = np.array(q, float)
    if kind == "tri":          # hollow triangle: generalisation / realisation
        L, W = 2.6, 1.5
        pts = [q, q - L * v + W * n, q - L * v - W * n]
        ax.add_patch(Polygon(pts, closed=True, fc="white", ec=color, lw=0.7, zorder=5))
        return q - L * v
    if kind in ("dia", "odia"):  # composition (filled) / aggregation (hollow)
        L, W = 3.4, 1.2
        pts = [q, q - L / 2 * v + W * n, q - L * v, q - L / 2 * v - W * n]
        ax.add_patch(Polygon(pts, closed=True, fc=color if kind == "dia" else "white",
                             ec=color, lw=0.7, zorder=5))
        return q - L * v
    if kind == "open":         # open arrow: dependency / association direction
        L, W = 2.2, 1.1
        ax.plot([*(q - L * v + W * n)[:1], q[0], (q - L * v - W * n)[0]],
                [(q - L * v + W * n)[1], q[1], (q - L * v - W * n)[1]],
                color=color, lw=0.7, zorder=5)
        return q
    return q


def link(ax, pts, *, end=None, start=None, ls="-", color=INK, lw=0.7):
    pts = [np.array(p, float) for p in pts]
    if end:
        pts[-1] = _head(ax, pts[-2], pts[-1], end, color)
    if start:
        pts[0] = _head(ax, pts[1], pts[0], start, color)
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=color, lw=lw, ls=ls, zorder=2)


def bus_tree(ax, parent, children, bx, *, ls="-"):
    """Children stacked under `parent`, joined to it by one vertical bus at x=bx
    with a single hollow triangle under the parent."""
    py = parent.y
    tip = (bx, py)
    lowest = min(c.l[1] for c in children)
    link(ax, [(bx, lowest), tip], end="tri", ls=ls)
    for c in children:
        ax.plot([bx, c.x], [c.l[1], c.l[1]], color=INK, lw=0.7, ls=ls, zorder=2)


def pkg(ax, x, y, w, h, title, path=None):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=1.5",
                                fc="#fbfbfb", ec=GREY, lw=0.6, zorder=0))
    t = txt(ax, x + 1.6, y + h - 2.6, title, "small", ha="left", size=9)
    if path:
        txt(ax, x + w - 1.6, y + h - 2.6, path, "mono", ha="right", size=8.5, color=GREY)
    return t


def fig_3_1():
    H = 240
    fig, ax = canvas(H)
    Y = 9            # everything above the legend strip

    # --- applications -------------------------------------------------------
    pkg(ax, 2, Y + 211, 156, 18, "застосунки з графічним інтерфейсом",
        "recorder/ui.py, viewer/app.py, actuation/ui.py")
    for i, (n, d) in enumerate([("RecorderApp", "запис сесій"),
                                ("ViewerApp", "розмітка й перегляд"),
                                ("LiveControlApp", "керування в реальному часі")]):
        x = 6 + i * 51
        Cls(ax, x, Y + 213, n, w=46)
        txt(ax, x + 23, Y + 221.8, d, "small", size=8.5)

    # --- capture --------------------------------------------------------------
    pkg(ax, 2, Y + 169, 64, 39, "захоплення кадрів", "capture/")
    g = Cls(ax, 17, Y + 183, "Grabber", stereo="«interface»", methods=["grab()", "close()"], w=32)
    pg = Cls(ax, 4, Y + 171.5, "PortalGrabber", w=29)
    mg = Cls(ax, 37, Y + 171.5, "MssGrabber", w=26)
    jy = Y + 180.5
    link(ax, [(g.b[0], jy), g.b], end="tri", ls="--")
    ax.plot([pg.t[0], mg.t[0]], [jy, jy], color=INK, lw=0.7, ls="--", zorder=2)
    for c in (pg, mg):
        ax.plot([c.t[0], c.t[0]], [c.t[1], jy], color=INK, lw=0.7, ls="--", zorder=2)

    # --- actuation ------------------------------------------------------------
    pkg(ax, 69, Y + 169, 89, 39, "виконавчі пристрої", "actuation/")
    a_ = Cls(ax, 72, Y + 175.5, "Actuator", stereo="«interface»", w=40,
             methods=["send(Action)", "press_ability(name)", "service()", "close()"])
    ua = Cls(ax, 121, Y + 189, "UInputActuator", w=34)
    na = Cls(ax, 121, Y + 178, "NullActuator", w=34)
    ty_ = Y + 192.2
    link(ax, [ua.l, (116.5, ua.l[1]), (116.5, ty_), (a_.x + a_.w, ty_)], end="tri", ls="--")
    link(ax, [na.l, (116.5, na.l[1]), (116.5, ua.l[1])], ls="--")

    # --- detectors ------------------------------------------------------------
    pkg(ax, 2, Y + 109, 66, 57, "детектори", "perception/")
    d = Cls(ax, 6, Y + 147, "Detector", stereo="«interface»", w=56,
            methods=["detect(Frame) → Perception"])
    names = ["YoloRingDetector", "DinoRingDetector", "TrainedHeadDetector",
             "FallbackDetector", "PerceiverDetector"]
    ds = [Cls(ax, 13, Y + 138.6 - i * 6.4, n, w=40, size=8.6) for i, n in enumerate(names)]
    bus_tree(ax, d, ds, 9, ls="--")
    yolo, dino, head, fb, pd = ds
    link(ax, [fb.r, (58, fb.r[1]), (58, d.y)], start="odia", end="open")
    txt(ax, 56.8, (fb.r[1] + d.y) / 2 - 3, "2", "small", ha="right", size=8.5)

    # --- perception_v2 --------------------------------------------------------
    pkg(ax, 71, Y + 109, 87, 57, "конвеєр виявлення", "perception_v2/")
    pc = Cls(ax, 100, Y + 152, "Perceiver", w=26)
    ob = Cls(ax, 76, Y + 140, "Observer", w=24)
    sp = Cls(ax, 126, Y + 140, "SelectParams", w=28)
    link(ax, [ob.t, (ob.t[0], pc.l[1]), pc.l], end="dia")
    link(ax, [sp.t, (sp.t[0], pc.r[1]), pc.r], end="dia")
    # Observer reads the YOLO detector and the trained DINOv2 heads
    link(ax, [ob.l, (64, ob.l[1]), (64, yolo.r[1]), yolo.r], end="open", ls="--")
    link(ax, [(64, yolo.r[1]), (64, head.r[1]), head.r], end="open", ls="--")
    # PerceiverDetector adapts a Perceiver to the Detector protocol
    link(ax, [pd.r, (69.5, pd.r[1]), (69.5, Y + 161.2), (pc.t[0], Y + 161.2), pc.t], end="open")
    txt(ax, 71.5, Y + 159.3, "адаптер", "small", ha="left", size=8.5)
    # the stage contract Observation -> Decision -> Detection
    o = Cls(ax, 74, Y + 118, "Observation", stereo="«dataclass»", w=25)
    de = Cls(ax, 108, Y + 118, "Decision", stereo="«dataclass»", w=20)
    dt = Cls(ax, 136, Y + 118, "Detection", stereo="«dataclass»", w=21)
    link(ax, [o.r, de.l], end="open")
    link(ax, [de.r, dt.l], end="open")
    txt(ax, (o.r[0] + de.l[0]) / 2, Y + 115.6, "select", "mono", size=8.5)
    txt(ax, (de.r[0] + dt.l[0]) / 2, Y + 115.6, "emit", "mono", size=8.5)
    link(ax, [ob.b, (ob.b[0], o.y + o.h)], end="open", ls="--")
    txt(ax, ob.b[0] + 1.2, Y + 133.5, "observe", "mono", ha="left", size=8.5)
    link(ax, [pc.b, (pc.b[0], Y + 134), (dt.t[0], Y + 134), dt.t], end="open", ls="--")
    txt(ax, (pc.b[0] + dt.t[0]) / 2 + 4, Y + 136.2, "perceive", "mono", size=8.5)

    # --- policy -------------------------------------------------------------
    pkg(ax, 2, Y + 59, 156, 47, "ознаки, моделі політики, виконання плану", "policy/")
    fs = Cls(ax, 5, Y + 92, "FeatureSpec", w=25)
    fbld = Cls(ax, 34, Y + 92, "FeatureBuilder", w=32)
    link(ax, [fbld.l, fs.r], end="open")
    dv = Cls(ax, 30, Y + 72.3, "Derived", stereo="«абстрактний»", w=40,
             methods=["read(t, det, telem)"])
    link(ax, [dv.t, fbld.b], end="dia")
    txt(ax, dv.t[0] + 1.4, dv.t[1] + 1.6, "*", "small", ha="left", size=9.5)
    fr = Cls(ax, 5, Y + 61.5, "FacingRate", w=23)
    rc = Cls(ax, 31, Y + 61.5, "Recency", w=18)
    lu = Cls(ax, 52, Y + 61.5, "LastUV", w=16)
    jy = Y + 69.6
    link(ax, [(dv.b[0], jy), dv.b], end="tri")
    ax.plot([fr.t[0], lu.t[0]], [jy, jy], color=INK, lw=0.7, zorder=2)
    for c in (fr, rc, lu):
        ax.plot([c.t[0], c.t[0]], [c.t[1], jy], color=INK, lw=0.7, zorder=2)

    nm = Cls(ax, 76, Y + 94, "torch.nn.Module", w=35, fc=FILL, ec=GREY)
    models = [Cls(ax, 84, Y + 85 - i * 8.5, n, w=28)
              for i, n in enumerate(["HybridPolicy", "VectorPolicy", "ChunkPolicy"])]
    bus_tree(ax, nm, models, 80)

    ce = Cls(ax, 119, Y + 90, "ChunkExecutor", w=35)
    ee = Cls(ax, 119, Y + 80, "EnsembleExecutor", w=35)
    stack(ax, 136.5, Y + 68, [("без спільного предка,", "small"),
                              ("спільний протокол:", "small"),
                              ("set_chunk(),", "mono"), ("advance(dt)", "mono")])

    # --- speed rule ---------------------------------------------------------
    pkg(ax, 2, Y + 28, 78, 29, "правило керування швидкістю", "speed_control.py")
    sc = Cls(ax, 22, Y + 40.5, "SpeedController", w=34, methods=["decide(t, telem)"])
    cfg = Cls(ax, 4, Y + 29.6, "SpeedControlConfig", w=37, size=8.6)
    stt = Cls(ax, 43, Y + 29.6, "SpeedControlState", w=35, size=8.6)
    link(ax, [(30, cfg.y + cfg.h), (30, sc.y)], end="dia")
    link(ax, [(50, stt.y + stt.h), (50, sc.y)], end="dia")

    # --- safety -------------------------------------------------------------
    pkg(ax, 83, Y + 28, 75, 29, "засоби безпеки й опорний контур")
    for n, (x, y) in zip(["LiveInputMonitor", "InRaceGate", "Tracker", "PurePursuit"],
                         [(86, 42), (122, 42), (86, 31.5), (122, 31.5)]):
        Cls(ax, x, Y + y, n, w=34)

    # --- recording ----------------------------------------------------------
    pkg(ax, 2, Y + 0, 64, 26, "запис сесій", "recorder/, replay/")
    ew = Cls(ax, 5, Y + 12, "EpisodeWriter", w=28)
    er = Cls(ax, 36, Y + 12, "EpisodeReader", w=28)
    sf = Cls(ax, 36, Y + 2, "SparseFrames", w=28)
    link(ax, [sf.t, er.b], end="odia")
    txt(ax, sf.t[0] + 1.4, Y + 10.2, "0..1", "small", ha="left", size=8.5)

    # --- data structures ----------------------------------------------------
    pkg(ax, 69, Y + 0, 89, 26, "структури даних, dataclass(frozen=True)", "schemas.py")
    pe = Cls(ax, 72, Y + 12, "Perception", w=24)
    tk = Cls(ax, 104, Y + 12, "Tick", w=16)
    nt = Cls(ax, 130, Y + 12, "NavTarget", w=22)
    fm = Cls(ax, 72, Y + 2, "Frame", w=16)
    tl = Cls(ax, 92, Y + 2, "Telemetry", w=22)
    ac = Cls(ax, 130, Y + 2, "Action", w=22)
    link(ax, [pe.r, tk.l], end="dia")
    link(ax, [nt.l, tk.r], end="dia")
    link(ax, [tl.l, fm.r], end="dia")
    link(ax, [(107, tl.y + tl.h), (107, tk.y)], end="dia")
    link(ax, [ac.l, (118, ac.l[1]), (118, tk.y)], end="dia")
    # writer writes Ticks; reader yields Frames
    link(ax, [ew.t, (ew.t[0], Y + 20.6), (112, Y + 20.6), tk.t], end="open", ls="--")
    link(ax, [er.r, (67.5, er.r[1]), (67.5, fm.l[1]), fm.l], end="open", ls="--")

    # --- legend -------------------------------------------------------------
    ly = 4.0
    x = 3

    def sample(x, end=None, start=None, ls="-", label=""):
        link(ax, [(x, ly), (x + 9, ly)], end=end, start=start, ls=ls)
        txt(ax, x + 10.2, ly, label, "small", ha="left", size=8.5)

    sample(3, end="tri", ls="--", label="реалізація інтерфейсу")
    sample(43, end="tri", label="успадкування")
    sample(73, start="dia", label="композиція")
    sample(101, start="odia", label="агрегація")
    sample(127, end="open", ls="--", label="використання")
    return save(fig, "fig_3_1_class_diagram.png")


FIGURES = {
    "3_1": fig_3_1,
    "1_1": fig_1_1,
    "1_2": fig_1_2,
    "2_1": fig_2_1,
    "2_4": fig_2_4,
    "2_2": fig_2_2,
    "2_5": fig_2_5,
}

if __name__ == "__main__":
    keys = sys.argv[1:] or list(FIGURES)
    for k in keys:
        FIGURES[k]()
