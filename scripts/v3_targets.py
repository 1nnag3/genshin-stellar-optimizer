"""8-gold protected targets re-searched under the 7.3 V3 beta (build 7.2.52): Sandrone, Vesna, and Tsaritsa on field.

From scratch with the main-ranking gold rules (carry_ladder: nothing owned, limited 5-stars 1 + constellations + 1 per
signature, free four-stars), plus the player's rules: every team has a healer or shielder (gdu.account.PROTECTORS), no
bought signatures for Mitya, Danica or Tsaritsa, Sandrone never with Cryo Traveler or Faruzan, Valeriy only beside Mitya C2.
Tsaritsa on field (Blessing of Honor) goes up to C6 (modelled 2026-11-16) when run with --tsaritsa-c6.

Per carry: screen every legal exactly-8-gold team, grade the leaders on a plan grid, refine the best, also refine the
previous best builds as seeds (including earlier runs of this script), then random restarts until the time cap or until
--patience restarts in a row bring no 0.1% gain. Search-limited.
Writes results/unified/v3_7252/targets_<carry>.json.

    python scripts/v3_targets.py --carries Sandrone,Vesna,Tsaritsa --minutes 14
    python scripts/v3_targets.py --tsaritsa-c6 --ban Odette --suffix _no_odette --minutes 8
"""
import argparse,glob,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from dataclasses import asdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'src')]
import carry_ladder as L
from gdu.account import has_protection,valeriy_allowed
from gdu.unified_pipeline import lower_priority
from search_pruning import Plateau,within
OUT = ROOT/'results/unified/v3_7252'
NO_SIG = set()  # every signature can be bought (user, 2026-11-17)
BANNED = set()  # characters left out entirely (--ban, e.g. Odette)


def ok(m):
    names = {n for n,_,_ in m}
    return has_protection(names) and valeriy_allowed(m) and not any(s and n in NO_SIG for n,_,s in m) and not names&BANNED


def seeds(carry):
    """Previous best 8-gold builds for this carry, as (members, plan, gear)."""
    files = glob.glob(str(ROOT/'results/unified/account_fi/**/targets.json'),recursive=True)+glob.glob(str(ROOT/'results/unified/team_check/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/tsaritsa_*/*.json'))+glob.glob(str(ROOT/'results/unified/carry_ladder/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/v3_7252/targets_*.json'))  # earlier runs of this script: re-refining them is cheap
    rows = []
    for f in files:
        try:
            d = json.load(open(f))
        except Exception:
            continue
        for r in (d.values() if isinstance(d,dict) else d):
            if not isinstance(r,dict) or 'members' not in r or 'gear' not in r or 'plan' not in r:
                continue
            m = tuple(sorted(tuple(x) for x in r['members']))
            try:
                if L.gold_of(m)!=8 or not ok(m) or L.carry_of(m)!=carry:
                    continue
            except Exception:
                continue
            if carry=='Tsaritsa' and r['plan'].get('tsaritsa_mode')!='honor':
                continue
            rows.append((r['dps'],m,r['plan'],r['gear']))
    best = {}
    for v,m,p,g in sorted(rows,key=lambda x:-x[0]):
        best.setdefault(m,(m,p,g))
    return list(best.values())[:8]


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--carries',default='Sandrone,Vesna,Tsaritsa')
    p.add_argument('--minutes',type=float,default=14.)
    p.add_argument('--grid',type=int,default=40)
    p.add_argument('--refine',type=int,default=8)
    p.add_argument('--tsaritsa-c6',action='store_true')
    p.add_argument('--suffix',default='')
    p.add_argument('--ban',default='',help='comma-separated characters to leave out, e.g. Odette')
    p.add_argument('--patience',type=int,default=24,help='stop restarts after this many in a row with no gain of 0.1%% (search_pruning.Plateau)')
    a = p.parse_args()
    BANNED.update(x for x in a.ban.split(',') if x)
    lower_priority()
    rng = random.Random(20261116)
    OUT.mkdir(parents=True,exist_ok=True)
    if a.tsaritsa_c6:
        # carry_ladder caps on-field Tsaritsa at C5; allow C6 now that it's modelled. Only the main process enumerates teams.
        _opts = L.options
        L.options = lambda carry,name:[(name,c,s) for c in range(7) for s in (False,True)] if carry=='Tsaritsa' and name=='Tsaritsa' else _opts(carry,name)
    with ProcessPoolExecutor(8,initializer=lower_priority) as pool:
        for carry in a.carries.split(','):
            t0 = time.time()
            left = lambda:a.minutes-(time.time()-t0)/60
            file = OUT/f'targets_{carry}{a.suffix}.json'
            state = {}
            def keep(m,rec,label):
                k = str(m)
                if k not in state or rec['dps']>state[k]['dps']+.5:
                    state[k] = rec
                    file.write_text(json.dumps(state),encoding='utf-8')
                    print(f"  {label} {L.Allocation(tuple(m)).label()}: {rec['dps']:,.0f}",flush=True)
            allocs = [m for m in L.allocations(carry,{8}) if ok(m)]
            print(f'{carry}: {len(allocs)} legal protected 8-gold teams',flush=True)
            scored = sorted(pool.map(L.quick,[(carry,m) for m in allocs],chunksize=25),key=lambda x:-x[0])
            lead = within(scored,groups=lambda m:tuple(n for n,_,_ in m))[:a.grid]
            graded = sorted(pool.map(L.grid,[(carry,m) for _,m in lead],chunksize=2),key=lambda x:-x[0])
            jobs = {str(m):(carry,m,plan,None) for _,m,plan in graded[:a.refine]}
            for m,plan,gear in seeds(carry):
                ms = L.team_of(m)
                jobs[str(m)+'#seed'] = (carry,m,{**asdict(L.PLANS[carry](ms)),**plan},gear)
            print(f'{carry}: graded {len(graded)}, refining {len(jobs)} ({time.time()-t0:.0f}s)',flush=True)
            running = {pool.submit(L.refine_job,j) for j in jobs.values()}
            while running:
                done,running = wait(running,return_when=FIRST_COMPLETED)
                for f in done:
                    try:
                        m,rec = f.result()
                    except Exception as e:
                        print('  refine failed',repr(e)[:160],flush=True)
                        continue
                    keep(m,rec,'refine')
            plateau = Plateau(patience=a.patience)
            def pick():
                rows = sorted(state.values(),key=lambda r:-r['dps'])[:3]
                if not rows or left()<=0 or plateau.done(carry):
                    return None
                r = rng.choice(rows)
                return carry,tuple(tuple(x) for x in r['members']),r,rng.randrange(2**31)
            running = {pool.submit(L.ils,j) for j in [pick() for _ in range(8)] if j}
            steps = 0
            while running:
                done,running = wait(running,return_when=FIRST_COMPLETED)
                for f in done:
                    steps += 1
                    try:
                        m,rec = f.result()
                        keep(m,rec,'step')
                    except Exception as e:
                        print('  step failed',repr(e)[:160],flush=True)
                    plateau.record(carry,max(r['dps'] for r in state.values()))
                    j = pick()
                    if j:
                        running.add(pool.submit(L.ils,j))
            top = sorted(state.values(),key=lambda r:-r['dps'])[:5]
            print(f'{carry}: done in {time.time()-t0:.0f}s, {steps} restarts. Top:',flush=True)
            for r in top:
                print(f"    {r['dps']:>9,.0f}  {L.Allocation(tuple(tuple(x) for x in r['members'])).label()}",flush=True)
