# -*- coding: utf-8 -*-
"""Route of the holdout course with the operator's intervention onsets."""
import json, os
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt

FIG='/tmp/claude-1000/-home-plat-fedora-Projects-diploma-docs/10d05db5-32e6-45ac-a7d5-28be3d506578/scratchpad/fig'
ROOT='data/episodes'
INK,GREEN,RED,MUTED='#13233B','#0F6E56','#C0392B','#76828F'

def track(ep):
    xs=[]; ys=[]; src=[]
    for line in open(f'{ROOT}/{ep}/ticks.jsonl'):
        if not line.strip(): continue
        try: r=json.loads(line)
        except: continue
        t=r.get('telem') or {}; a=r.get('action') or {}
        if not t.get('in_race'): continue
        x,y=t.get('x'),t.get('y')
        if not isinstance(x,(int,float)) or not isinstance(y,(int,float)): continue
        xs.append(x); ys.append(y); src.append(a.get('source'))
    return xs,ys,src

ref_x,ref_y,_=track('g6_wildStalom_default_opt1')
evals=[e for e in sorted(os.listdir(ROOT)) if e.startswith('g6_wildStalom_default_eval')]
onx=[]; ony=[]
for e in evals:
    xs,ys,src=track(e)
    prev=None
    for x,y,s in zip(xs,ys,src):
        if s=='human' and prev!='human': onx.append(x); ony.append(y)
        prev=s
print('reference points:',len(ref_x),'| flights:',len(evals),'| onsets:',len(onx))

fig,ax=plt.subplots(figsize=(8.8,6.6))
ax.plot(ref_x,ref_y,'-',lw=2.6,color=GREEN,alpha=.85,label='еталонний заїзд людини',zorder=2)
ax.scatter(onx,ony,s=90,color=RED,alpha=.40,edgecolors='none',
           label=f'події втручання оператора ({len(onx)})',zorder=3)
ax.scatter([ref_x[0]],[ref_y[0]],s=230,marker='*',color=INK,zorder=4,label='старт')
ax.set_aspect('equal'); ax.set_xticks([]); ax.set_yticks([])
for sp in ax.spines.values(): sp.set_visible(False)
ax.legend(frameon=False,fontsize=14,loc='upper left')
fig.savefig(f'{FIG}/map.png',dpi=190,bbox_inches='tight',facecolor='white')
print('  map')
