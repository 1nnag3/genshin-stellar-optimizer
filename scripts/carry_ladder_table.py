"""The 1-8 gold comparison across the five carries, from the ladder and the earlier from-scratch searches, replayed under one scenario.

One core at low priority. Writes results/unified/carry_ladder/table.json and table.md.
"""
import json,sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'src'),str(ROOT/'scripts')]
import carry_ladder as L
from gdu.characters import Allocation
from gdu.evaluate import Gear
from gdu.optimizer import FightContext,normalize_gear
from gdu.rotation import Plan
from gdu.unified_pipeline import lower_priority
R = ROOT/'results/unified'


def rows():
    out = {}
    for f in ('carry_ladder/state.json','sandrone_scratch/state.json','tsaritsa_scratch/state.json','mitya_scratch/state.json'):
        p = R/f
        if not p.exists():
            continue
        for r in json.loads(p.read_text()).values():
            m = tuple(sorted(tuple(x) for x in r['members']))
            if not (1<=L.gold_of(m)<=8) or not L.legal(m):
                continue
            c = L.carry_of(m)
            if L.EXCLUDE.get(c,set())&{x[0] for x in m}:
                continue
            if m not in out or r['dps']>out[m][0]['dps']:
                out[m] = (r,c)
    return out


def replay(r):
    ms = L.team_of([tuple(x) for x in r['members']])
    return FightContext(ms,Plan(**{**r['plan']}),L.SC).dps([normalize_gear(Gear(**g)) for g in r['gear']])


if __name__=='__main__':
    lower_priority()
    best = {}
    for m,(r,c) in rows().items():
        k = (c,L.gold_of(m))
        if k not in best or r['dps']>best[k]['dps']:
            best[k] = r
    table = {}
    for (c,g),r in sorted(best.items()):
        v = replay(r)
        table[f'{c}|{g}'] = dict(carry=c,gold=g,dps=v,saved=r['dps'],configuration=Allocation(tuple(tuple(x) for x in r['members'])).label(),
            plan=r['plan'],gear=r['gear'],split={k:round(x) for k,x in r['character_dps'].items()})
    (R/'carry_ladder/table.json').write_text(json.dumps(table,indent=1),encoding='utf-8')
    print('gold |'+'|'.join(f'{c:>10}' for c in L.CARRIES))
    for g in range(1,9):
        print(f'{g:>4} |'+'|'.join(f"{table[f'{c}|{g}']['dps']:>10,.0f}" if f'{c}|{g}' in table else f"{'-':>10}" for c in L.CARRIES))
    print('\nreplay mismatches',[(k,round(v['saved']),round(v['dps'])) for k,v in table.items() if abs(v['dps']-v['saved'])>1])
    for k,v in table.items():
        print(k,round(v['dps']),v['configuration'])
