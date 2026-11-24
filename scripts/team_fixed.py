"""Tier-list conditions: every five-star at C0 with a non-signature weapon, four-stars at C6, Cryo Traveler with Exaiphanes Blade.

Each team's investment is fixed, so only gear and rotation are searched: a plan grid, refines of the best plans, then random
restarts until --patience restarts pass without a 0.1% gain or the time cap. Same gear rules as carry_ladder.py (non-signature
four-stars are R5, standard five-stars R1, Exaiphanes Blade R5). Gold limits don't apply here: Yae is allowed at C0, and Exaiphanes Blade is treated as the
Traveler's signature so the search can't swap it out. Rows go to results/unified/team_check/fixed_state.json. Search-limited.
"""
import argparse,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'scripts'))
import carry_ladder as L
from gdu.unified_pipeline import lower_priority
from search_pruning import Plateau
OUT = ROOT/'results/unified/team_check'
TEAMS = {'CMC':('Tsaritsa','Odette','Danica'),'Sandrone':('Tsaritsa','Odette','Danica'),'Tsaritsa':('Yae','Odette','Danica'),
       'Wriothesley':('Tsaritsa','Odette','Danica'),'Mitya':('Tsaritsa','Odette','Danica'),'Cyno':('Tsaritsa','Yae','Danica')}


def setup():
    """Lifts the project gold rules that forbid Yae C0 and a Traveler signature, and names Exaiphanes Blade as that signature."""
    lower_priority()
    import os
    from dataclasses import replace
    from gdu.rotation import BASELINE,HIGHEST_ONLY
    L.SC = replace(HIGHEST_ONLY if os.environ.get('GDU_TEAM_SC')=='highest' else BASELINE,free_beams=True,name='team_fixed')
    import gdu.characters as C
    from gdu.data import character
    character('CMC')['signature'] = 'Exaiphanes Blade'
    lenient = lambda n,c,s:0
    C.char_gold = lenient
    L.char_gold = lenient


def members(carry,cmc_sig=True):
    return tuple(sorted([(n,6 if n=='CMC' else 0,n=='CMC' and cmc_sig) for n in (carry,)+TEAMS[carry]]))


def grid_job(job):
    setup()
    return L.grid(job)
def refine_job(job):
    setup()
    return L.refine_job(job)
def ils_job(job):
    setup()
    return L.ils(job)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--carries',default=','.join(TEAMS))
    p.add_argument('--workers',type=int,default=12)
    p.add_argument('--minutes',type=float,default=12.)
    p.add_argument('--patience',type=int,default=40)
    p.add_argument('--refine',type=int,default=6)
    p.add_argument('--free-cmc-weapon',action='store_true')
    a = p.parse_args()
    setup()
    rng = random.Random(20261110)
    import os
    file = OUT/('fixed_state_highest.json' if os.environ.get('GDU_TEAM_SC')=='highest' else 'fixed_state.json')
    state = json.loads(file.read_text()) if file.exists() else {}
    def save():
        file.write_text(json.dumps(state),encoding='utf-8')
    with ProcessPoolExecutor(max_workers=a.workers,initializer=setup) as pool:
        for carry in a.carries.split(','):
            m = members(carry,not a.free_cmc_weapon)
            key = f'{carry}|{m}'
            t0 = time.time()
            left = lambda:a.minutes-(time.time()-t0)/60
            def keep(rec,label):
                rec.update(carry=carry,target=carry)
                if key not in state or rec['dps']>state[key]['dps']+.5:
                    state[key] = rec
                    save()
                    print(f"  {label} {rec['dps']:,.0f}",flush=True)
            # The grid samples plans; run it several times with different seeds by varying nothing but the sample.
            graded = sorted(pool.map(grid_job,[(carry,m)]*1),key=lambda x:-x[0])
            print(f'{carry} {m}: grid {graded[0][0]:,.0f}',flush=True)
            jobs = [(carry,m,graded[0][2],None)]
            running = {pool.submit(refine_job,j) for j in jobs}
            while running:
                done,running = wait(running,return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        _,rec = f.result()
                    except Exception as e:
                        print('  job failed',repr(e)[:300],flush=True)
                        continue
                    keep(rec,'refine')
            plateau = Plateau(patience=a.patience)
            def pick():
                if key not in state or plateau.done(0) or left()<=0:
                    return None
                return carry,m,state[key],rng.randrange(2**31)
            running = {pool.submit(ils_job,j) for j in [pick() for _ in range(a.workers)] if j}
            steps = 0
            while running:
                done,running = wait(running,return_when=FIRST_COMPLETED)
                for f in done:
                    steps += 1
                    try:
                        _,rec = f.result()
                    except Exception as e:
                        print('  job failed',repr(e)[:300],flush=True)
                        continue
                    keep(rec,'step')
                    plateau.record(0,state[key]['dps'])
                    j = pick()
                    if j:
                        running.add(pool.submit(ils_job,j))
            print(f"{carry} done in {time.time()-t0:.0f}s, {steps} restarts: {state[key]['dps']:,.0f}",flush=True)
    print('done',flush=True)
