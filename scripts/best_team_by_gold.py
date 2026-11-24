"""Best team per carry at a gold budget, from scratch (Generic mode): Sandrone, Vesna, and Tsaritsa on field.

Generic rules (scripts/carry_ladder.py): nothing owned; a limited 5-star costs 1 gold plus 1 per constellation and 1 for
its signature; free four-stars at fixed constellations; four-stars at R5, weapon-banner four-stars at R1; talents 10;
Stygian fight (120 s from 0 Energy). Every team has a healer or shielder (gdu.account.PROTECTORS).
Tsaritsa on field (Blessing of Honor) goes up to C6 with --tsaritsa-c6.

Per carry: screen every legal team at exactly --gold, grade the leaders on a plan grid, refine the best, also refine
earlier best builds as seeds, then random restarts until --minutes or until --patience restarts in a row bring no 0.1%
gain. Search-limited: a longer run can find a little more.
Writes results/unified/best_team_by_gold/targets_<carry><suffix>.json. (Earlier name: v3_targets.py.)

    python scripts/best_team_by_gold.py --carries Tsaritsa --gold 6 --tsaritsa-c6 --minutes 10
    python scripts/best_team_by_gold.py --carries Sandrone,Vesna --gold 8 --minutes 10
    python scripts/best_team_by_gold.py --gold 8 --ban Odette --suffix _no_odette
"""
import argparse,glob,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from dataclasses import asdict
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'src')]
import carry_ladder as L
from gdu.account import compositions,has_protection
from gdu.unified_pipeline import lower_priority
from search_pruning import Plateau,within
OUT = ROOT/'results/unified/best_team_by_gold'
NO_SIG = set()  # every signature can be bought (user, 2026-11-17)
BANNED = set()  # characters left out entirely (--ban, e.g. Odette)
GOLD = 8  # gold budget (--gold); every team found costs exactly this much


def ok(m, carry=None):
    """A team the search may keep: protected, no banned character, and (given the carry) the Generic rules, so seeds from
    older results can't bring back a team today's rules forbid (pools, Sandrone's exclusions, the Valeriy/Alyosha rule)."""
    names = {n for n,_,_ in m}
    if carry is not None:
        pools = {tuple(sorted(t)) for t in compositions(carry)}
        if not L.legal(m) or tuple(sorted(names - {carry})) not in pools or L.EXCLUDE.get(carry, set()) & names:
            return False
    return has_protection(names) and not any(s and n in NO_SIG for n,_,s in m) and not names&BANNED


def seeds(carry):
    """Previous best 8-gold builds for this carry, as (members, plan, gear)."""
    files = glob.glob(str(ROOT/'results/unified/account_fi/**/targets.json'),recursive=True)+glob.glob(str(ROOT/'results/unified/team_check/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/tsaritsa_*/*.json'))+glob.glob(str(ROOT/'results/unified/carry_ladder/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/v3_7252/targets_*.json')) + glob.glob(str(ROOT/'results/unified/best_team_by_gold/targets_*.json'))  # earlier runs: re-refining them is cheap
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
                if L.gold_of(m) != GOLD or not ok(m, carry) or L.carry_of(m)!=carry:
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
    p.add_argument('--gold',type=int,default=8,help='gold budget in Generic mode (from scratch); default 8')
    p.add_argument('--patience',type=int,default=24,help='stop restarts after this many in a row with no gain of 0.1%% (search_pruning.Plateau)')
    a = p.parse_args()
    BANNED.update(x for x in a.ban.split(',') if x)
    GOLD = a.gold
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
            allocs = [m for m in L.allocations(carry, {GOLD}) if ok(m)]
            print(f'{carry}: {len(allocs)} legal protected {GOLD}-gold teams',flush=True)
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
