"""Extends the five-carry ladder above 8 gold for chosen carries, using the frontier rule from search_pruning.py.

Level g screens only one-gold upgrades of every level g-1 team within 70% of that level's best (plus each member set's best),
instead of all ~10-30k legal teams. Then the same steps as carry_ladder.py: quick screen, plan grid, refine, and random restarts
around the leaders, stopped by a plateau or a per-level time cap. Rows go into the ladder's own state.json. Search-limited.
"""
import argparse,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts'))
import carry_ladder as L
from gdu.characters import Allocation,char_gold
from gdu.data import write_json_atomic
from gdu.unified_pipeline import lower_priority
from search_pruning import Plateau,frontier,within

if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--carries',default='Sandrone,Tsaritsa')
    p.add_argument('--levels',default='9-12')
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--minutes-level',type=float,default=7.)
    p.add_argument('--grid',type=int,default=40)
    p.add_argument('--refine',type=int,default=4)
    p.add_argument('--patience',type=int,default=12)
    a = p.parse_args()
    lo,hi = map(int,a.levels.split('-'))
    lower_priority()
    rng = random.Random(20261109)
    file = L.OUT/'state.json'
    state = json.loads(file.read_text())
    def save():
        write_json_atomic(file, state)
    def keep(m,rec,label):
        k = str(m)
        if k not in state or rec['dps']>state[k]['dps']+.5:
            state[k] = rec
            save()
            print(f"  {label} {rec['gold_from_scratch']}g {Allocation(tuple(m)).label()}: {rec['dps']:,.0f}",flush=True)
            return True
        return False
    def rows(carry,g):
        return sorted([r for r in state.values() if r['target']==carry and r['gold_from_scratch']==g],key=lambda r:-r['dps'])
    with ProcessPoolExecutor(max_workers=a.workers,initializer=lower_priority) as pool:
        for carry in a.carries.split(','):
            for g in range(lo,hi+1):
                t0 = time.time()
                left = lambda:a.minutes_level-(time.time()-t0)/60
                prev = [(r['dps'],tuple(sorted(tuple(x) for x in r['members']))) for r in rows(carry,g-1)]
                leaders = [m for _,m in within(prev,groups=lambda m:tuple(n for n,_,_ in m))]
                from gdu.account import with_partner_cons
                raw_cands = frontier(leaders,[],lambda n:L.options(carry,n),lambda x:char_gold(*x))
                cands = list({with_partner_cons(m) for m in raw_cands})
                cands = [m for m in cands
                         if L.gold_of(m)==g and L.legal(m) and not (L.EXCLUDE.get(carry,set())&{x[0] for x in m})]
                print(f'{carry} {g}g: {len(leaders)} leaders from {g-1}g, {len(cands)} candidates',flush=True)
                scored = sorted(pool.map(L.quick,[(carry,m) for m in cands],chunksize=10),key=lambda x:-x[0])
                level = within(scored,groups=lambda m:tuple(n for n,_,_ in m),limit=a.grid)
                graded = sorted(pool.map(L.grid,[(carry,m) for _,m in level],chunksize=2),key=lambda x:-x[0])
                running = {pool.submit(L.refine_job,(carry,m,plan,None)) for _,m,plan in graded[:a.refine]}
                while running and left()>0:
                    done,running = wait(running,timeout=30,return_when=FIRST_COMPLETED)
                    for f in done:
                        try:
                            m,rec = f.result()
                        except Exception as e:
                            print('  job failed',repr(e)[:200],flush=True)
                            continue
                        keep(m,rec,'refine')
                for f in running:
                    f.cancel()
                plateau = Plateau(patience=a.patience)
                def pick():
                    rs = rows(carry,g)[:2]
                    if not rs or plateau.done(g):
                        return None
                    r = rng.choice(rs)
                    return carry,tuple(tuple(x) for x in r['members']),r,rng.randrange(2**31)
                running = {pool.submit(L.ils,j) for j in [pick() for _ in range(a.workers)] if j} if left()>0 else set()
                steps = 0
                while running:
                    done,running = wait(running,return_when=FIRST_COMPLETED)
                    for f in done:
                        steps += 1
                        try:
                            m,rec = f.result()
                        except Exception as e:
                            print('  job failed',repr(e)[:200],flush=True)
                            continue
                        keep(m,rec,'step')
                        plateau.record(g,rows(carry,g)[0]['dps'] if rows(carry,g) else 0.)
                        j = pick() if left()>0 else None
                        if j:
                            running.add(pool.submit(L.ils,j))
                best = rows(carry,g)
                print(f"{carry} {g}g done in {time.time()-t0:.0f}s, {steps} restarts: {best[0]['dps']:,.0f} {Allocation(tuple(tuple(x) for x in best[0]['members'])).label()}" if best else f'{carry} {g}g: nothing',flush=True)
    print('done',flush=True)
