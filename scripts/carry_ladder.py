"""Best team from scratch at each gold level from 1 to 8, for each of five carries: Sandrone, Vesna, Tsaritsa, Mitya and Danica.

Main-ranking gold rules, with nothing owned. New limited characters cost 1 plus constellations plus 1 for the signature, and Yae costs
her constellation (C1 or C2) plus the signature. Alyosha, Cryo Traveler, Faruzan and Diona are C6 and free, and Qiqi is C2 and free.
Sucrose is C6 and free and joins every carry except Vesna. Mizuki (standard banner, on-field Stellar Swirl carry) is C0 and free,
with her signature at 1 gold. Valeriy (Mitya only) and Alyosha are free: C6 beside Mitya C2+ or
Odette C2+ respectively, otherwise C2 (gdu.account.partner_cons). Sandrone never gets Cryo Traveler or Faruzan, as the player ruled
them out, but may use C6 Diona or C6 Beidou. Tsaritsa stops at C5 as a carry, since her on-field C6 isn't modeled. Sandrone's beam plan is unrestricted.

Each level screens every legal team with one quick plan, grades the best on a small plan grid, refines the closest, and then spends
the rest of its time on random restarts around each level's leaders. Earlier from-scratch results are used as starting points.
Eight workers at below-normal priority and a hard time limit per carry. State is saved on every improvement. Search-limited.
"""
import argparse,copy,json,os,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from dataclasses import asdict,replace
from itertools import product
from pathlib import Path
for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[name] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from gdu.account import PARTNER_C6,compositions,partner_rule_ok
from gdu.characters import Allocation,char_gold
from gdu.constants import ELEMENT
from gdu.data import write_json_atomic
from gdu.evaluate import Gear
from gdu.optimizer import (FightContext, SETS_BY_ELEMENT, _result, initial_gear, normalize_gear, quick_rolls,
                           refine, rotation_trials, weapon_choices, weapon_room)
from gdu.rotation import BASELINE,Plan,carry_plan,default_plan,honor_plan,mitya_plan,mizuki_plan
from gdu.unified_pipeline import lower_priority,record
from gdu.weapons import account_weapons,signature_of,weapons_for
from search_pruning import Plateau,within
SC = replace(BASELINE,free_beams=True,name='carry_ladder')
OUT = ROOT/'results/unified/carry_ladder'
CARRIES = ('Sandrone','Vesna','Tsaritsa','Mitya','Mizuki')
FREE = {'Alyosha':6,'CMC':6,'Faruzan':6,'Diona':6,'Qiqi':2,'Valeriy':6,'Beidou':6,'Sucrose':6,'Qingping':6,'Yanfei':6,'Chongyun':6,'Keqing':0}
EXCLUDE = {'Sandrone':{'CMC','Faruzan'}}
PLANS = {'Sandrone':default_plan,'Vesna':default_plan,'Tsaritsa':honor_plan,'Mitya':mitya_plan,'Mizuki':mizuki_plan,
       'Wriothesley':lambda ms:carry_plan(ms,'Wriothesley'),'Cyno':lambda ms:carry_plan(ms,'Cyno'),'CMC':lambda ms:carry_plan(ms,'CMC')}
SEEDS = {'Sandrone':[('sandrone_scratch/state.json','dict'),('sandrone/ranked.json','list')],'Vesna':[('vesna/ranked.json','list')],
       'Tsaritsa':[('tsaritsa_scratch/state.json','dict')],'Mitya':[('mitya_scratch/state.json','dict')],'Mizuki':[]}


def options(carry,name):
    if name in PARTNER_C6:
        return [(name,2,False),(name,6,False)]   # legal() keeps the one the partner rule gives
    if name=='Mizuki':
        return [(name,0,False),(name,0,True)]   # standard five-star: C0 in Generic mode, signature 1 gold
    if name in FREE:
        return [(name,FREE[name],False)]
    if name=='Yae':
        return [(name,c,s) for c in (1,2) for s in (False,True)]
    top = 5 if (carry=='Tsaritsa' and name=='Tsaritsa') else 6
    sigs = (False,True) if signature_of(name) else (False,)
    return [(name,c,s) for c in range(top+1) for s in sigs]


def legal(members):
    d = {n:c for n,c,_ in members}
    return partner_rule_ok(members)


def allocations(carry,golds):
    for trio in compositions(carry):
        if EXCLUDE.get(carry,set())&set(trio):
            continue
        for picks in product(*(options(carry,n) for n in sorted((carry,)+trio))):
            if sum(char_gold(*p) for p in picks) in golds and legal(picks):
                yield picks


def team_of(m):
    return sorted(Allocation(tuple(m)).as_members(),key=lambda x:x.name)
def gold_of(m):
    return sum(char_gold(*x) for x in m)
def carry_of(m):
    if any(x[0]=='Mizuki' for x in m):
        return 'Mizuki'   # she holds the field, so Tsaritsa beside her is a support
    return next(c for c in CARRIES if any(x[0]==c for x in m) and (c not in ('Tsaritsa','Mitya','Danica') or not any(y[0] in ('Sandrone','Vesna') for y in m)))


BUILDS = {}


def builds():
    """Each character's sets and main stats from saved results. Starting points only."""
    if BUILDS:
        return BUILDS
    best = {}
    for f in list((ROOT/'results/unified').glob('*/state.json'))+[ROOT/'results/unified/sandrone/ranked.json',ROOT/'results/unified/vesna/ranked.json']:
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        for r in (d.values() if isinstance(d,dict) else d):
            if not isinstance(r,dict) or 'gear' not in r:
                continue
            for n,g in zip(r['names'],r['gear']):
                if n not in best or r['dps']>best[n][0]:
                    best[n] = (r['dps'],g)
    BUILDS.update({n:g for n,(_,g) in best.items()})
    return BUILDS


def start_gear(carry,members,ranked=True):
    """Starting gear for the screen: each character's saved build (sets and main stats) or the default, with a weapon
    from their pool that has a copy free. Characters whose signature the team buys pick first, so a support can't take
    the only copy before them (2026-12-06: Odette took the only Beyond the Chrysalis ahead of a Vesna that bought it).
    With ranked, the carry then gets the ranked gear of carry_start(); start_candidates() scores both versions."""
    gear = initial_gear(FightContext(members,PLANS[carry](members),SC))
    out = [None]*len(members)
    B = builds()
    order = sorted(range(len(members)), key=lambda k: not members[k].signature)
    pools = []
    for k in order:
        m,g = members[k],gear[k]
        pool = account_weapons(m.name,m.signature,SC) if SC.account else weapons_for(m.name,m.signature,SC.allow_battle_pass)
        pools.append(pool)
        if m.name in B and B[m.name]['artifact_set'] in SETS_BY_ELEMENT[ELEMENT[m.name]]:
            b = copy.deepcopy(B[m.name])
            b['weapon'] = signature_of(m.name) if m.signature else b['weapon'] if b['weapon'] in pool else g.weapon
            g = Gear(**b)
        # A team that buys the signature starts with it, also for a character with no saved build; otherwise the screen
        # scores the signature gold as wasted and drops those teams (2026-12-05: Tsaritsa C6R1 screened like C6R0).
        if m.signature and signature_of(m.name) in pool:
            g.weapon = signature_of(m.name)
        out[k] = normalize_gear(g)
    # A saved weapon may be another member's only option. Backtrack across preferences.
    _, picked = weapon_choices([members[k] for k in order], SC, pools, [out[k].weapon for k in order])
    for k, weapon in zip(order, picked):
        out[k].weapon = weapon
    if ranked:
        carry_start(carry,members,out)
    return out


def start_candidates(carry,members):
    """The screen's two starting points: saved builds as they are, and the same with the carry on its ranked gear.

    Ranked gear lifts a carry with no saved build, but it can be worse than a saved one (a Silverdawn Tsaritsa build
    screened 418.0k on its saved artifacts and 373.7k on the ranked ones), so both are scored and the better one kept."""
    base = start_gear(carry,members,ranked=False)
    ranked = copy.deepcopy(base)
    carry_start(carry,members,ranked)
    return [base] if ranked==base else [base,ranked]


def best_start(carry,members,sc,plan=None):
    """(dps, gear) of the better starting point from start_candidates() on one fight."""
    ctx = FightContext(members,plan or PLANS[carry](members),sc)
    return max(((ctx.dps(g),g) for g in start_candidates(carry,members)),key=lambda x:x[0])


START_GEAR_FILE = ROOT/'data/unified/mechanics/carry_start_gear.json'
START_GEAR = {}


def start_gear_table():
    """data/unified/mechanics/carry_start_gear.json (scripts/rank_carry_weapons.py), read once."""
    if not START_GEAR and START_GEAR_FILE.exists():
        START_GEAR.update(json.loads(START_GEAR_FILE.read_text(encoding='utf-8')))
    return START_GEAR


def carry_start(carry,members,gear):
    """Give the carry the ranked starting gear, in place: the first weapon in carry_start_gear.json's list that is in the
    carry's pool with a copy free (unless the team buys the signature, which it keeps), and the listed set and main stats.

    Without this the screen started a carry with no saved build on a support default (Tsaritsa: Favonius Warbow, Starspark)
    unless the team bought the signature, so every R0 team screened far below its refined score: Tsaritsa C6R0 / Odette C2R0 /
    Alyosha C6R0 / Yae C1R0 screened 385k and refined to 654k, behind R1 teams that already held Silverdawn (2026-12-05).
    The list is a model ranking over the Generic ladder's builds; refinement searches the carry's gear again anyway."""
    row = start_gear_table().get(carry)
    i = next((k for k,m in enumerate(members) if m.name==carry),None)
    if row is None or i is None:
        return
    m = members[i]
    g = copy.deepcopy(gear[i])
    if not m.signature:
        pool = account_weapons(m.name,False,SC) if SC.account else weapons_for(m.name,False,SC.allow_battle_pass)
        g.weapon = next((w for w in row['weapons'] if w in pool and weapon_room(w,gear,i,SC)),g.weapon)
    g.artifact_set = row['artifact_set']
    g.sands,g.goblet,g.circlet = row['sands'],row['goblet'],row['circlet']
    quick_rolls(g,name=m.name)
    gear[i] = normalize_gear(g)


def quick(job):
    """Starting-gear score of one allocation. job = (carry, members) or (carry, members, fight seconds): a shorter fight
    ranks allocations almost exactly like the full one at a fraction of the cost (scripts/best_team_by_gold.py pre-screen)."""
    lower_priority()
    carry,m = job[:2]
    sc = replace(SC,fight_seconds=job[2]) if len(job) > 2 else SC
    # Screening ranks teams on borrowed starting gear, whose ER isn't tuned yet, so missed Bursts aren't penalised here;
    # refine applies Scenario.require_bursts.
    sc = replace(sc,require_bursts=False)
    ms = team_of(m)
    return best_start(carry,ms,sc)[0],m


def grid(job):
    """A small sample of the carry's own rotation choices, on starting gear."""
    lower_priority()
    carry,m = job
    ms = team_of(m)
    base = PLANS[carry](ms)
    gear = best_start(carry,ms,replace(SC,require_bursts=False),base)[1]
    trials = [base]+[p for p in rotation_trials(ms,base,openings=False,free_beams=True) if tuple(p.order)==tuple(base.order)]
    rng = random.Random(str(m))
    trials = trials[:1]+rng.sample(trials[1:],min(24,len(trials)-1))
    best = (0.,base)
    for p in trials:
        v = FightContext(ms,p,replace(SC,require_bursts=False)).dps(gear)
        if v>best[0]:
            best = (v,p)
    return best[0],m,asdict(best[1])


def finish(res,m,carry=None):
    rec = record(res,SC)
    rec['gold_from_scratch'] = gold_of(m)
    rec['target'] = carry or carry_of(m)
    return rec


def refine_job(job):
    lower_priority()
    carry,m,plan,gear_ = job
    alloc = Allocation(tuple(m))
    ms = team_of(m)
    gear = [normalize_gear(Gear(**g)) for g in gear_] if gear_ else best_start(carry,ms,SC,Plan(**plan))[1]
    return m,finish(refine(alloc,_result(alloc,FightContext(ms,Plan(**plan),SC),gear,'screen'),SC,deep=False),m,carry=carry)


def stat_options(n,field):
    from gdu.optimizer import HP_DAMAGE_KITS
    vody = n=='Vody'
    hp_kit = n in HP_DAMAGE_KITS
    sands = ['hp_pct','er','em'] if vody else (['atk_pct','em','er','hp_pct'] if hp_kit else ['atk_pct','em','er'])
    goblet = ['hp_pct','em','elemental'] if vody else (['atk_pct','em','elemental','hp_pct'] if hp_kit else ['atk_pct','em','elemental'])
    circlet = ['hp_pct','cr','cd'] if vody else (['atk_pct','cr','cd','em','hp_pct'] if hp_kit else ['atk_pct','cr','cd','em'])
    return dict(sands=sands,goblet=goblet,circlet=circlet)[field]


def ils(job):
    lower_priority()
    carry,m,best,seed = job
    rng = random.Random(seed)
    alloc = Allocation(tuple(m))
    ms = team_of(m)
    gear = [normalize_gear(Gear(**g)) for g in best['gear']]
    plan = Plan(**best['plan'])
    for _ in range(rng.choice((2,3,4,6))):
        i = rng.randrange(len(ms))
        n = ms[i].name
        move = rng.choice(('weapon','weapon','set','set','stat','er','plan','plan'))
        if move=='weapon':
            wpool = account_weapons(n,ms[i].signature,SC) if SC.account else weapons_for(n,ms[i].signature,SC.allow_battle_pass)
            pool = [w for w in wpool if weapon_room(w,gear,i,SC)]
            if pool:
                gear[i].weapon = rng.choice(pool)
        elif move=='set':
            gear[i].artifact_set = rng.choice(SETS_BY_ELEMENT[ELEMENT[n]] + (['RW'] if SC.account else []))
        elif move=='stat':
            f = rng.choice(('sands','goblet','circlet'))
            setattr(gear[i],f,rng.choice(stat_options(n,f)))
        elif move=='er':
            gear[i].rolls['er'] = rng.choice((0,2,4,6,8,10))
            quick_rolls(gear[i],name=n)
        else:
            trials = list(rotation_trials(ms,plan,openings=False,free_beams=True))
            if trials:
                plan = rng.choice(trials)
    gear = [normalize_gear(g) for g in gear]
    return m,finish(refine(alloc,_result(alloc,FightContext(ms,plan,SC),gear,'ils'),SC,deep=False),m,carry=carry)


def seed_rows(carry):
    rows = []
    for name,kind in SEEDS[carry]:
        f = ROOT/'results/unified'/name
        if not f.exists():
            continue
        d = json.loads(f.read_text())
        d = list(d.values()) if kind=='dict' else d[:40]
        for r in d:
            m = tuple(sorted(tuple(x) for x in r['members']))
            if 1<=gold_of(m)<=8 and legal(m) and carry_of(m)==carry and not (EXCLUDE.get(carry,set())&{x[0] for x in m}):
                rows.append((r['dps'],m,r))
    rows.sort(key=lambda x:-x[0])
    return rows


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--workers',type=int,default=8)
    p.add_argument('--carries',default=','.join(CARRIES))
    p.add_argument('--minutes-each',type=float,default=22.)
    p.add_argument('--grid',type=int,default=40)
    p.add_argument('--refine',type=int,default=3)
    p.add_argument('--patience',type=int,default=0)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--out',default=str(OUT))
    a = p.parse_args()
    lower_priority()
    rng = random.Random(20261107)
    out = Path(a.out)
    out.mkdir(parents=True,exist_ok=True)
    file = out/'state.json'
    state = json.loads(file.read_text()) if file.exists() else {}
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
    with ProcessPoolExecutor(max_workers=a.workers,initializer=lower_priority) as pool:
        for carry in a.carries.split(','):
            t0 = time.time()
            left = lambda:a.minutes_each-(time.time()-t0)/60
            allocs = [m for m in allocations(carry,set(range(1,9)))]
            rng.shuffle(allocs)
            if a.limit:
                allocs = allocs[:a.limit]
            print(f'{carry}: {len(allocs)} allocations',flush=True)
            scored = sorted(pool.map(quick,[(carry,m) for m in allocs],chunksize=25),key=lambda x:-x[0])
            keepers = {}
            for g in range(1,9):
                # Only teams within 70% of the level's leader go on, plus each team's best, capped at --grid.
                level = within([x for x in scored if gold_of(x[1])==g],groups=lambda m:tuple(n for n,_,_ in m),limit=a.grid)
                for _,m in level:
                    keepers[str(m)] = m
            graded = sorted(pool.map(grid,[(carry,m) for m in keepers.values()],chunksize=2),key=lambda x:-x[0])
            print(f'{carry}: screened and graded {len(graded)} in {time.time()-t0:.0f}s',flush=True)
            jobs = {}
            for g in range(1,9):
                for _,m,plan in [x for x in graded if gold_of(x[1])==g][:a.refine]:
                    jobs[str(m)] = (carry,m,plan,None)
            for _,m,r in seed_rows(carry)[:10]:
                ms = team_of(m)
                jobs[str(m)] = (carry,m,{**asdict(PLANS[carry](ms)),**r['plan']},r['gear'])
            running = {pool.submit(refine_job,j) for j in jobs.values()}
            while running and left()>0:
                finished,running = wait(running,timeout=30,return_when=FIRST_COMPLETED)
                for fut in finished:
                    try:
                        m,rec = fut.result()
                    except Exception as e:
                        print('  job failed',repr(e)[:200],flush=True)
                        continue
                    keep(m,rec,'refine')
            for f in running:
                f.cancel()
            plateau = Plateau(patience=a.patience) if a.patience else None
            def level_best(g):
                return max([r['dps'] for r in state.values() if r['target']==carry and r['gold_from_scratch']==g],default=0.)
            def open_levels():
                return [g for g in range(1,9) if level_best(g)>0 and not (plateau and plateau.done(g))]
            def pick():
                levels = open_levels()
                if not levels:
                    return None
                g = rng.choice(levels)
                rows = sorted([r for r in state.values() if r['target']==carry and r['gold_from_scratch']==g],key=lambda r:-r['dps'])[:2]
                if not rows:
                    rows = sorted([r for r in state.values() if r['target']==carry],key=lambda r:-r['dps'])[:2]
                r = rng.choice(rows)
                return carry,tuple(tuple(x) for x in r['members']),r,rng.randrange(2**31)
            running = set()
            if any(r['target']==carry for r in state.values()) and left()>0:
                running = {pool.submit(ils,j) for j in [pick() for _ in range(a.workers)] if j}
            steps = 0
            while running:
                finished,running = wait(running,return_when=FIRST_COMPLETED)
                for fut in finished:
                    steps += 1
                    try:
                        m,rec = fut.result()
                    except Exception as e:
                        print('  job failed',repr(e)[:200],flush=True)
                        continue
                    keep(m,rec,'step')
                    if plateau:
                        plateau.record(gold_of(m),level_best(gold_of(m)))
                    job = pick() if left()>0 else None
                    if job:
                        running.add(pool.submit(ils,job))
            print(f'{carry}: done in {time.time()-t0:.0f}s, {steps} restarts',flush=True)
            for g in range(1,9):
                rows = sorted([r for r in state.values() if r['target']==carry and r['gold_from_scratch']==g],key=lambda r:-r['dps'])
                if rows:
                    print(f"  {g}g {rows[0]['dps']:,.0f} {Allocation(tuple(tuple(x) for x in rows[0]['members'])).label()}",flush=True)
    print('done',flush=True)
