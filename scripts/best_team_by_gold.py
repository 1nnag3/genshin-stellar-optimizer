"""Best team per carry at a gold budget, from scratch (Generic mode): Sandrone, Vesna, and Tsaritsa on field
(also Mitya and Mizuki with --carries; every carry in carry_ladder.CARRIES works).

Generic rules (scripts/carry_ladder.py): nothing owned; a limited 5-star costs 1 gold plus 1 per constellation and 1 for
its signature; free four-stars at fixed constellations; four-stars at R5, weapon-banner four-stars at R1; talents 10;
Stygian fight (120 s from 0 Energy). Every team has a healer or shielder (gdu.account.PROTECTORS).
Tsaritsa on field (Blessing of Honor) goes up to C6 with --tsaritsa-c6.

Per carry: screen every legal team at exactly --gold, grade the leaders on a plan grid, refine the best, also refine
earlier best builds as seeds, then random restarts until --minutes or until --patience restarts in a row bring no 0.1%
gain. Search-limited: a longer run can find a little more.
The seeds include the best saved builds one gold cheaper, each upgraded by one gold (a constellation, or the signature
swapped in) with its gear and plan kept. Every such upgrade is a team at this budget, so the search starts from what the
cheaper level already found and a level can't come out below the one before it. The quick screen alone can miss those
teams: it scores on borrowed starting gear and only the top few are refined.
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
from search_pruning import Plateau,upgrades,within
from gdu.account import with_partner_cons
from gdu.weapons import signature_of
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


PRE_SCREEN_S = 60.  # pre-screen fight length; 60 s ranks like 120 s (rank correlation 0.98-0.99 on 300-team samples)
PRE_KEEP = .08  # share of allocations re-scored over the full fight, at least PRE_MIN, plus each composition's best two
PRE_MIN = 300


def shortlist(carry, allocs, pool):
    """Allocations worth a full-length quick score: the best PRE_KEEP (at least PRE_MIN) on a PRE_SCREEN_S fight, plus the
    two best of every composition. Small levels skip the pre-screen."""
    if len(allocs) <= 2 * PRE_MIN:
        return allocs
    pre = sorted(pool.map(L.quick, [(carry, m, PRE_SCREEN_S) for m in allocs], chunksize=25), key=lambda x: -x[0])
    keep = {m for _, m in pre[:max(PRE_MIN, int(PRE_KEEP * len(pre)))]}
    seen = {}
    for _, m in pre:
        k = tuple(n for n, _, _ in m)
        if seen.get(k, 0) < 2:
            seen[k] = seen.get(k, 0) + 1
            keep.add(m)
    return [m for m in allocs if m in keep]


def carried_by(m, plan, carry):
    """Whether a saved build is this carry's team. Mitya and Tsaritsa can share a team, so their builds are told apart by the
    plan (Mitya's Overload mode, Tsaritsa's Blessing of Honor) rather than by L.carry_of, which always names Tsaritsa."""
    if carry == 'Mitya':
        return plan.get('mitya_mode') == 'overload' and any(n == 'Mitya' for n,_,_ in m)
    if carry == 'Tsaritsa':
        return plan.get('tsaritsa_mode') == 'honor' and plan.get('mitya_mode') != 'overload' and any(n == 'Tsaritsa' for n,_,_ in m)
    return L.carry_of(m) == carry


def upgraded(m, plan, gear, carry):
    """One-gold upgrades of a saved build (members m), each with the build's gear and plan; the signature is swapped in
    when that is the upgrade. Partner constellations (Valeriy, Alyosha) follow the Generic rule."""
    by_name = dict(zip((n for n,_,_ in m), gear))
    out = []
    for u in upgrades(tuple(m), lambda n: L.options(carry, n), lambda x: L.gold_of([x])):
        u = tuple(sorted(tuple(x) for x in with_partner_cons(u)))
        if L.gold_of(u) != GOLD or not ok(u, carry) or not carried_by(u, plan, carry):
            continue
        old = {n: s for n,_,s in m}
        g = []
        for n,_,s in u:
            x = dict(by_name[n])
            if s and not old[n]:
                x['weapon'] = signature_of(n)
            g.append(x)
        out.append((u, plan, g))
    return out


def rescore(job):
    """A saved build's dps under today's engine (saved scores can predate a data change)."""
    lower_priority()
    from gdu.evaluate import Gear
    from gdu.optimizer import FightContext,normalize_gear
    from gdu.rotation import Plan
    carry,raw,plan,gear = job
    ms = L.team_of(raw)
    by_name = dict(zip((n for n,_,_ in raw), gear))
    try:
        p = Plan(**{k:v for k,v in {**asdict(L.PLANS[carry](ms)),**plan}.items() if k in Plan.__dataclass_fields__})
        return FightContext(ms,p,L.SC).dps([normalize_gear(Gear(**by_name[m.name])) for m in ms])
    except Exception:
        return 0.


def seeds(carry, pool=None):
    """Earlier best builds for this carry at this budget, plus one-gold upgrades of the best builds one gold cheaper, as
    (members, plan, gear). With pool, both kinds are re-scored under today's engine before the best are kept (up to 3 builds
    each of 40 teams at this budget and 24 one gold cheaper), since saved scores from before a data change can be far off."""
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
                if L.gold_of(m) not in (GOLD, GOLD-1) or not ok(m, carry) or not carried_by(m, r['plan'], carry):
                    continue
            except Exception:
                continue
            rows.append((r['dps'],m,r['plan'],r['gear'],r['members']))
    # Several builds per team go to the re-score, since a stale saved score can rank a team's best build below a worse one.
    exact,cheaper = {},{}
    for v,m,p,g,raw in sorted(rows,key=lambda x:-x[0]):
        bucket = exact if L.gold_of(m) == GOLD else cheaper
        if len(bucket.setdefault(m,[])) < 3:
            bucket[m].append((tuple(tuple(x) for x in raw),p,g))

    def ranked(bucket,teams):
        flat = [b for builds in list(bucket.values())[:teams] for b in builds]
        if pool is None or not flat:
            return [builds[0] for builds in bucket.values()]
        now = list(pool.map(rescore,[(carry,raw,p,g) for raw,p,g in flat]))
        out = {}
        for v,b in sorted(zip(now,flat),key=lambda z:-z[0]):
            out.setdefault(tuple(sorted(b[0])),b)
        return list(out.values())

    exact = ranked(exact,40)
    parents = ranked(cheaper,24)
    ups = {}
    for raw,p,g in parents[:4]:
        for u,pu,gu in upgraded(raw,p,g,carry):
            ups.setdefault(u,(u,pu,gu))
    def by_name(raw,g):
        gear = dict(zip((n for n,_,_ in raw),g))
        return [gear[n] for n,_,_ in sorted(raw)]
    return [(tuple(sorted(raw)),p,by_name(raw,g)) for raw,p,g in exact[:8]]+list(ups.values())[:16]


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
    p.add_argument('--update',action='store_true',help='skip the screen: refine earlier best builds and upgrades of the cheaper level only')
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
            if a.update:
                # Update mode: no screen. The earlier best builds at this budget and the one-gold upgrades of the cheaper
                # level's best (re-scored under today's engine by seeds()) are refined, then restarts run as usual.
                graded = []
                print(f'{carry}: update mode, no screen',flush=True)
            else:
                allocs = [m for m in L.allocations(carry, {GOLD}) if ok(m)]
                print(f'{carry}: {len(allocs)} legal protected {GOLD}-gold teams',flush=True)
                scored = sorted(pool.map(L.quick,[(carry,m) for m in shortlist(carry,allocs,pool)],chunksize=25),key=lambda x:-x[0])
                lead = within(scored,groups=lambda m:tuple(n for n,_,_ in m))[:a.grid]
                graded = sorted(pool.map(L.grid,[(carry,m) for _,m in lead],chunksize=2),key=lambda x:-x[0])
            jobs = {str(m):(carry,m,plan,None) for _,m,plan in graded[:a.refine]}
            for m,plan,gear in seeds(carry,pool):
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
