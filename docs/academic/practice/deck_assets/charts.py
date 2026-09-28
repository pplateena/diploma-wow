# -*- coding: utf-8 -*-
import json, os, glob
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

FIG = '/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad/fig'
INK, BODY, MUTED = '#13233B', '#36454F', '#76828F'
AMBER, GREEN, RED, PURPLE = '#9A620F', '#0F6E56', '#C0392B', '#463EA0'
CARD, EDGE = '#F3F5F7', '#DDE2E8'
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 15,
                     'axes.edgecolor': EDGE, 'axes.labelcolor': BODY,
                     'xtick.color': BODY, 'ytick.color': BODY,
                     'axes.spines.top': False, 'axes.spines.right': False})


def save(fig, name):
    fig.savefig(f'{FIG}/{name}.png', dpi=190, bbox_inches='tight',
                facecolor='white')
    plt.close(fig)
    print('  ', name)


# 1 — dose-response: pixel influence vs staying on target
fig, ax = plt.subplots(figsize=(9.0, 4.6))
lbl = ['лише\nтелеметрія', 'зображення\n8 епох', 'зображення\n8 епох (поперед.)',
       'зображення\n60 епох, заморож.']
val = [92.6, 83.3, 79.2, 75.5]
bars = ax.bar(lbl, val, color=[GREEN, '#8FB8A8', '#C3A98F', AMBER], width=.62)
ax.axhline(86.9, ls='--', lw=2, color=PURPLE)
ax.text(3.46, 87.6, 'людина-пілот  86,9 %', color=PURPLE, fontsize=14,
        ha='right', fontweight='bold')
for b, v in zip(bars, val):
    ax.text(b.get_x() + b.get_width() / 2, v + .8, f'{v:.1f} %'.replace('.', ','),
            ha='center', fontsize=16, fontweight='bold', color=INK)
ax.set_ylim(70, 96); ax.set_ylabel('частка керування у бік цілі')
ax.tick_params(axis='x', labelsize=13)
save(fig, 'dose')

# 2 — DAgger share: offline error up, live interventions down
fig, ax = plt.subplots(figsize=(9.0, 4.6))
share = [0, 9.7, 30, 40, 50]
rmse = [0.7258, 0.7390, 0.7659, 0.7980, 0.8161]
ax.plot(share, rmse, 'o-', lw=3, ms=10, color=AMBER, label='похибка на відкладеному наборі')
for i, (x, y) in enumerate(zip(share, rmse)):
    ax.annotate(f'{y:.4f}'.replace('.', ','), (x, y), textcoords='offset points',
                xytext=(26 if i == 0 else 0, 11), ha='center', fontsize=13,
                color=INK, fontweight='bold')
ax.set_xlabel('частка даних виправлень оператора, %')
ax.set_ylabel('похибка (RMSE)', color=AMBER)
ax.tick_params(axis='y', labelcolor=AMBER)
ax.set_ylim(0.70, 0.845)
from matplotlib.ticker import FuncFormatter
ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f'{v:.2f}'.replace('.', ',')))

ax2 = ax.twinx()
ax2.spines['right'].set_visible(True); ax2.spines['top'].set_visible(False)
ons_x, ons_y = [0, 9.7, 30, 50], [24, 23, 19, 17]
ax2.plot(ons_x, ons_y, 's--', lw=3, ms=10, color=GREEN, label='подій втручання на трасі')
for x, y in zip(ons_x, ons_y):
    ax2.annotate(str(y), (x, y), textcoords='offset points', xytext=(0, -22),
                 ha='center', fontsize=13, color=GREEN, fontweight='bold')
ax2.set_ylabel('подій втручання на трасі', color=GREEN)
ax2.tick_params(axis='y', labelcolor=GREEN); ax2.set_ylim(14, 27)
h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
ax.legend(h1 + h2, l1 + l2, loc='lower center', frameon=False, fontsize=13,
          bbox_to_anchor=(0.5, -0.36), ncol=2)
save(fig, 'dagger')

# 3 — dataset composition
fig, ax = plt.subplots(figsize=(9.0, 3.4))
sets = ['оцінювальні\n29 заїздів', 'виправлення\n36 заїздів', 'демонстрації\n38 заїздів']
frames = [30819, 43375, 124313]
oper = [12813, 29172, 124103]
tot = [132508, 147274, 124313]
y = range(len(sets))
ax.barh(y, [f / 1000 for f in frames], color='#B9C6D4', height=.55, label='кадрів, тис.')
ax.barh(y, [o / 1000 for o in oper], color=GREEN, height=.28,
        label='тактів під керуванням оператора, тис.')
for i, (f, o) in enumerate(zip(frames, oper)):
    ax.text(f / 1000 + 2.5, i + .12, f'{f:,}'.replace(',', ' '), va='center',
            fontsize=14, color=INK, fontweight='bold')
    ax.text(o / 1000 + 2.5, i - .17, f'{o:,}'.replace(',', ' '), va='center',
            fontsize=12, color=GREEN)
ax.set_yticks(list(y)); ax.set_yticklabels(sets, fontsize=13)
ax.set_xlabel('тисяч'); ax.set_xlim(0, 160)
ax.legend(frameon=False, fontsize=13, loc='lower right')
save(fig, 'data')
