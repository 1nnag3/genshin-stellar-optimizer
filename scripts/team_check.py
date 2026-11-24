"""Best 8-gold investment for fixed four-character teams, as on a community tier list.

Each team is "Carry:Member,Member,Member". Every legal allocation of those four at exactly --gold gets one quick score; the closest
(the frontier cut from search_pruning) get a plan grid, the best few a refine, and the rest of each team's time goes to random restarts
around its leaders until a plateau or the time cap. Same gold rules and gear search as carry_ladder.py (main-ranking gold, free beams).
Rows go to results/unified/team_check/state.json, keyed by team and allocation. Search-limited.
"""
import argparse,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from itertools import product
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts'))
import carry_ladder as L
from gdu.characters import Allocation
from gdu.unified_pipeline import lower_priority
from search_pruning import Plateau,within
OUT = ROOT/'results/unified/team_check'


def init(banner_r1=False):
    # 8-gold targets may use weapon-banner four-stars at R1 (user's rule, 2026-11-09).
    lower_priority()
    import gdu.weapons as W
    W.BANNER_4STAR_R1 = banner_r1


def parse(spec):
    carry,rest = spec.split(':')
    return carry,tuple(sorted([carry]+rest.split(',')))


def allocs(carry,names,gold):
    for picks in product(*(L.options(carry,n) for n in names)):
        if L.gold_of(picks)==gold and L.legal(picks):
            yield tuple(picks)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('teams',nargs='+')
    p.add_argument('--gold',type=int,default=8)
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--minutes',type=float,default=25.)
    p.add_argument('--grid',type=int,default=30)
    p.add_argument('--refine',type=int,default=4)
    p.add_argument('--patience',type=int,default=16)
    p.add_argument('--state',default='state.json')
    p.add_argument('--banner-r1',action='store_true')
    a = p.parse_args()
    lower_priority()
    OUT.mkdir(parents=True,exist_ok=True)
    file = OUT/a.state
    rng = random.Random(20261109)
    state = json.loads(file.read_text()) if file.exists() else {}
    def save():
        file.write_text(json.dumps(state),encoding='utf-8')
    with ProcessPoolExecutor(max_workers=a.workers,initializer=init,initargs=(a.banner_r1,)) as pool:
        for spec in a.teams:
            carry,names = parse(spec)
            team = '/'.join(names)
            t0 = time.time()
            left = lambda:a.minutes-(time.time()-t0)/60
            def rows():
                return sorted([r for r in state.values() if r['team']==team and r['carry']==carry],key=lambda r:-r['dps'])
            def keep(m,rec,label):
                k = f'{carry}|{m}'
                rec.update(team=team,carry=carry,target=carry)
                if k not in state or rec['dps']>state[k]['dps']+.5:
                    state[k] = rec
                    save()
                    print(f"  {label} {Allocation(tuple(m)).label()}: {rec['dps']:,.0f}",flush=True)
            cands = list(allocs(carry,names,a.gold))
            print(f'{carry} team {team}: {len(cands)} allocations at {a.gold} gold',flush=True)
            if not cands:
                continue
            scored = sorted(pool.map(L.quick,[(carry,m) for m in cands],chunksize=4),key=lambda x:-x[0])
            level = within(scored,groups=lambda m:next(x for x in m if x[0]==carry))[:a.grid]
            graded = sorted(pool.map(L.grid,[(carry,m) for _,m in level],chunksize=1),key=lambda x:-x[0])
            print(f'  quick best {scored[0][0]:,.0f}, grid best {graded[0][0]:,.0f} ({Allocation(graded[0][1]).label()})',flush=True)
            jobs = [(carry,m,plan,None) for _,m,plan in graded[:a.refine]]
            for r in L.seed_rows(carry) if carry in L.SEEDS else []:
                if r[1] and {x[0] for x in r[1]}==set(names) and L.gold_of(r[1])==a.gold:
                    jobs.append((carry,r[1],{**L.asdict(L.PLANS[carry](L.team_of(r[1]))),**r[2]['plan']},r[2]['gear']))
                    break
            running = {pool.submit(L.refine_job,j) for j in jobs}
            while running and left()>0:
                done,running = wait(running,timeout=30,return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        m,rec = f.result()
                    except Exception as e:
                        print('  job failed',repr(e)[:300],flush=True)
                        continue
                    keep(m,rec,'refine')
            for f in running:
                f.cancel()
            plateau = Plateau(patience=a.patience)
            def pick():
                rs = rows()[:3]
                if not rs or plateau.done(0):
                    return None
                r = rs[0] if rng.random()<.6 else rng.choice(rs)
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
                        print('  job failed',repr(e)[:300],flush=True)
                        continue
                    keep(m,rec,'step')
                    plateau.record(0,rows()[0]['dps'])
                    j = pick() if left()>0 else None
                    if j:
                        running.add(pool.submit(L.ils,j))
            best = rows()[0]
            print(f"{carry} done in {time.time()-t0:.0f}s, {steps} restarts: {best['dps']:,.0f} {best['configuration']}",flush=True)
    print('done',flush=True)
