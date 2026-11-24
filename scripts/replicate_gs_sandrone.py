"""Rebuilds The Genshin Scientist's C0 Sandrone sheet (KQM invest, talents Lv10) and scores it their way.

Their sheet (user screenshot, 2026-11-09): 270.5k DPS, 5.1M damage per 19 s rotation. Damage shares: Sandrone 50%, Odette 28%,
Tsaritsa 19%, Danica 3%. Rotation: (Danica E first rot) Odette EE, Danica Q, Tsaritsa QE, Sandrone CA E CA E Q.
  Sandrone C0  A Blade of Atonement R5, Disenchantment in Deep Shadow, 100 ER, ATK/ATK/CRIT DMG
  Tsaritsa C0  Jade Vista R1, Heart of the Furnace, 154 ER, ATK/ATK/CRIT DMG
  Odette C0    Silver Light R5, the 7.3 set (Epochal Advent), 100 ER, ATK/ATK/CRIT DMG
  Danica C0    Favonius Greatsword R5, Tenacity of the Millelith, 192 ER, ATK/ATK/ATK

Scored per rotation in steady state, with every Burst available (no Energy limit), against our usual 120 s fight from zero Energy.
Run under current data and under the pre-nerf beta (Tsaritsa 72%/108% Crown and 50% Love bonus; Epochal Advent working off field,
no Normal Attack sparks), each with additive and highest-only Jubilee. Writes results/unified/replicate_gs/sandrone.json.
"""
import copy,json,sys
from dataclasses import replace
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from gdu.artifacts import roll_value
from gdu.data import artifacts,character,weapons
from gdu.evaluate import Gear,TeamEval,base_stats,optimize_char_rolls
from gdu.optimizer import FightContext,normalize_gear
from gdu.rotation import BASELINE,HIGHEST_ONLY,Member,Plan,simulate
THEIRS = {'dps':270500,'share':{'Sandrone':.50,'Odette':.28,'Tsaritsa':.19,'Danica':.03},'rotation_s':19.}
MEMBERS = [Member('Danica',0,False),Member('Odette',0,False),Member('Sandrone',0,False),Member('Tsaritsa',0,False)]
BUILD = {'Danica':('Favonius Greatsword','ToM','atk_pct','atk_pct','atk_pct',1.92),'Odette':('Silver Light','Starspark','atk_pct','atk_pct','cd',1.00),
       'Sandrone':('Blade of Atonement','DDS','atk_pct','atk_pct','cd',1.00),'Tsaritsa':('Jade Vista','HotF','atk_pct','atk_pct','cd',1.54)}


def jade_vista_r1():
    """Their Jade Vista is R1. Our data holds R5 (R1 x2), so halve it in this process only."""
    for w in weapons()['alternatives']:
        if w['name']=='Jade Vista' and not w.get('_r1'):
            w['effect'] = dict(w['effect'],same_em=w['effect']['same_em']/2,other_atk_pct=w['effect']['other_atk_pct']/2)
            w['_r1'] = True


def prenerf():
    t = character('Tsaritsa')
    t['talents_lv10']['crown_sc'] = 0.72
    t['swirl_kit']['multipliers']['crown_swirl'] = 1.08
    t['burst_love_stellar_bonus'] = 0.5
    p4 = artifacts()['sets']['Starspark']['piece4']
    p4['on_field_only'] = False
    p4['spark_on_normal_attack'] = False


def plan(q_after=1):
    return Plan(order=['Odette','Danica','Tsaritsa','Sandrone'],ca_beams=[3,3],q_every={'Sandrone':1,'Tsaritsa':1,'Danica':1,'Odette':0},
                sandrone_q_mode='skill',sandrone_q_after=q_after)


def gear_for(holder):
    out = []
    for m in MEMBERS:
        w,s,sa,go,ci,er = BUILD[m.name]
        g = normalize_gear(Gear(w,s,sa,go,ci,{}))
        # ER rolls to reach their ER, on top of the 2 fixed ER rolls.
        have = base_stats(m.name,g,holder)['er']
        g.rolls = {'er':max(0,int(round((er-have)/roll_value('er'))))} if er>have+1e-6 else {}
        out.append(normalize_gear(g))
    return out


def steady(tl,dmg):
    """Damage per rotation and rotation length from the third rotation to the last complete one."""
    s = tl.cycle_starts
    a = tl.arrays['t']
    full = [(s[i],s[i+1]) for i in range(2,len(s)-1) if s[i+1]<=tl.fight]
    per = [dmg[:, (a>=x)&(a<y)].sum(axis=1) for x,y in full]
    dur = np.mean([y-x for x,y in full])
    return np.mean(per,axis=0),dur,len(full)


def score(sc,label):
    holder = type('H',(),{'names':[m.name for m in MEMBERS]})()
    gear = gear_for(holder)
    best = None
    for q_after in (0,1):
        p = plan(q_after)
        tl = simulate(MEMBERS,p,sc,None)  # no energy profile: every Burst is available
        ev = TeamEval(tl,sc)
        g = copy.deepcopy(gear)
        for _ in range(2):
            for i in range(4):
                optimize_char_rolls(ev,g,i)
        d = ev.character_damage(g)
        dpr,dur,n = steady(tl,d)
        if best is None or dpr.sum()/dur>best['dps']:
            best = dict(label=label,q_after=q_after,dps=float(dpr.sum()/dur),dpr=float(dpr.sum()),rotation_s=float(dur),rotations=n,
                      per_char={x:float(v/dur) for x,v in zip(tl.names,dpr)},share={x:float(v/dpr.sum()) for x,v in zip(tl.names,dpr)},
                      er={x:round(base_stats(x,gg,holder)['er'],3) for x,gg in zip(tl.names,g)},rolls={x:gg.rolls for x,gg in zip(tl.names,g)},gear=g)
    # Our usual measure for the same gear: 120 s from zero Energy.
    ctx = FightContext(MEMBERS,plan(best['q_after']),sc)
    best['ours_120s'] = float(ctx.dps(best.pop('gear')))
    return best


if __name__=='__main__':
    jade_vista_r1()
    out = []
    for data in ('current','prenerf'):
        if data=='prenerf':
            prenerf()
        for jub,base in (('additive',BASELINE),('highest-only',HIGHEST_ONLY)):
            sc = replace(base,free_beams=True,name='replicate')
            r = score(sc,f'{data}, {jub}')
            out.append(r)
            print(f"{r['label']:28s} steady {r['dps']:9,.0f} ({r['dps']/THEIRS['dps']:.3f} of theirs)  rotation {r['rotation_s']:.1f}s  120s-from-zero {r['ours_120s']:9,.0f}")
            print('    per character',{k:f"{v:,.0f} ({r['share'][k]:.0%}, theirs {THEIRS['share'][k]*THEIRS['dps']:,.0f})" for k,v in r['per_char'].items()})
            print('    ER',r['er'])
    d = ROOT/'results/unified/replicate_gs'
    d.mkdir(parents=True,exist_ok=True)
    (d/'sandrone.json').write_text(json.dumps(out,indent=1),encoding='utf-8')
