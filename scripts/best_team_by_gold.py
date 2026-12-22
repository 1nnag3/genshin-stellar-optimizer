"""Best team per carry at a gold budget: Sandrone, Vesna, and Tsaritsa on field (also Mitya and Mizuki with --carries;
every carry in carry_ladder.CARRIES works).

Two modes (AGENTS.md):
- Generic (default): from scratch (scripts/carry_ladder.py rules): nothing owned; a limited 5-star costs 1 gold plus 1 per
  constellation and 1 for its signature; free four-stars at fixed constellations; four-stars at R5, weapon-banner four-stars
  at R1; talents 10.
- Account (--account): your GOOD import (gdu.owned, gdu.account). Gold is only what a team costs on top of what you own:
  owned constellations and signatures, Traveler and the free four-stars cost 0; each new limited character, constellation or
  signature costs 1; limited characters stop at C2 (gdu.account.LIMITED_CAP). Only owned weapons (copy counts respected by
  gdu.optimizer.weapon_room), plus a signature the plan buys. Owned characters use their imported talent levels, new pulls 10.
  --unown Mitya,Tsaritsa treats those characters as not owned for this run (new pulls at full price, talents 10); the account
  file is not changed. --limited-cap N raises (or lowers) the C2 cap on limited characters for this run; the cap is a
  default plan rule (gdu.account.LIMITED_CAP), so with --limited-cap 6 the gold budget is the only limit.
Both: Stygian fight (120 s from 0 Energy); every team has a healer or shielder (gdu.account.PROTECTORS); Sandrone never with
Cryo Traveler or Faruzan. Generic uses carry_ladder's partner rules (Valeriy C6 beside Mitya C2+ and Alyosha C6 beside Odette
C2+, otherwise C2; gdu.account.partner_rule_ok). Account mode uses the constellations you own instead, plus the player's own
rule that Valeriy only joins on-field Mitya at exactly C2 (gdu.account.valeriy_allowed). --tsaritsa-c6 lets on-field Tsaritsa
(Blessing of Honor) reach C6, also past the account C2 cap.

Gold levels: --gold N searches teams costing exactly N. --gold max searches from --min-gold (default 0 in Account mode,
1 in Generic) up to the most a team can cost for that carry, one gold at a time, so each level seeds from gold - 1.
--gold N --min-gold M does M up to N. --minutes is per carry and level. A summary of every level is printed at the end.

Per carry and level: screen every legal team (large levels first on a 60 s pre-screen), grade the leaders on a plan grid,
refine the best, also refine earlier best builds as seeds, then random restarts until --minutes or until --patience restarts
in a row bring no 0.1% gain. Search-limited: a longer run can find a little more. --update skips the screen and only refines
the seeds before the restarts.
The seeds include the best saved builds one gold cheaper, each upgraded by one gold (a constellation, or the signature
swapped in) with its gear and plan kept. Every such upgrade is a team at this budget, so the search starts from what the
cheaper level already found and a level can't come out below the one before it. The quick screen alone can miss those
teams: it scores on borrowed starting gear and only the top few are refined. Saved seeds are re-scored under today's engine
before the best are kept. In Account mode the build's gear is reused if the account can equip it. Otherwise the saved plan
is scored with the current starting gear.
Writes results/unified/best_team_by_gold/targets_<carry>[_account][_<N>g]<suffix>.json. _<N>g is added when more than one
level is searched or in Account mode, so a single Generic level keeps the old name the Best Teams page reads.
(Earlier name: v3_targets.py.)

    python scripts/best_team_by_gold.py --carries Tsaritsa --gold 6 --tsaritsa-c6 --minutes 10
    python scripts/best_team_by_gold.py --carries Sandrone,Vesna --gold 8 --minutes 10
    python scripts/best_team_by_gold.py --gold 8 --ban Odette --suffix _no_odette
    python scripts/best_team_by_gold.py --account --carries Sandrone,Vesna,Tsaritsa,Mitya,Mizuki --gold max --minutes 5
    python scripts/best_team_by_gold.py --account --unown Mitya,Tsaritsa --gold 5 --minutes 5
"""
import argparse,os,glob,json,random,sys,time
from concurrent.futures import FIRST_COMPLETED,ProcessPoolExecutor,wait
from dataclasses import asdict,replace
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'src')]
import carry_ladder as L
import gdu.account as A
import gdu.characters
import gdu.owned
from gdu.account import compositions,has_protection,with_partner_cons
from gdu.data import write_json_atomic
from gdu.optimizer import can_equip_weapons
from gdu.rotation import BASELINE
from gdu.unified_pipeline import lower_priority
from gdu.weapons import account_weapons,signature_of
from search_pruning import Plateau,upgrades,within
OUT = ROOT/'results/unified/best_team_by_gold'
NO_SIG = set()  # every signature can be bought (user, 2026-11-17)
BANNED = set()  # characters left out entirely (--ban, e.g. Odette)
MODE = dict(account=False,tsaritsa_c6=False,roster=None)
SEED_GEAR = True  # In Account mode, keep usable saved gear. False restarts from starting gear.


def ok(m, carry=None):
    """A team the search may keep: protected, no banned character, and (given the carry) the mode's rules, so seeds from
    older results can't bring back a team today's rules forbid (pools, Sandrone's exclusions, the Valeriy/Alyosha rule)."""
    names = {n for n,_,_ in m}
    if carry is not None:
        pools = {tuple(sorted(t)) for t in compositions(carry)}
        if not L.legal(m) or tuple(sorted(names - {carry})) not in pools or L.EXCLUDE.get(carry, set()) & names:
            return False
    if os.environ.get('BTBG_BUY') and any((n,c,s) not in account_options(carry or '',n) for n,c,s in m):
        return False   # --buy: a seed that spends gold outside the list
    if not has_protection(m) or any(s and n in NO_SIG for n, _, s in m) or names & BANNED:
        return False
    # Skip unsupported teams before dispatching a batch, including saved seeds and upgrades.
    return not MODE['account'] or can_equip_weapons(L.team_of(m), L.SC)


def account_cost(name,cons,sig):
    """Extra gold over the account (gdu.account.member_cost), with on-field Tsaritsa allowed to C6 under --tsaritsa-c6."""
    roster = MODE['roster']
    if roster is None:
        roster = gdu.owned.characters()
    if name=='Tsaritsa' and MODE['tsaritsa_c6'] and cons>A.LIMITED_CAP:
        if name not in roster:
            return 1+cons+int(sig)
        have_c,have_s = roster[name]
        if cons<have_c or (have_s and not sig):
            raise ValueError(f'{name} cannot be downgraded')
        return (cons-have_c)+int(sig and not have_s)
    return A.member_cost(name,cons,sig,roster=roster)


def account_options(carry,name):
    roster = MODE['roster']
    if roster is None:
        roster = gdu.owned.characters()
    out = [(n,c,s) for n,c,s,_ in A.member_options(name,99,roster=roster)]
    if carry=='Tsaritsa' and name=='Tsaritsa' and MODE['tsaritsa_c6']:
        have_c,have_s = roster.get(name,(0,False))
        sigs = (True,) if have_s else (False,True)
        out += [(name,c,s) for c in range(max(A.LIMITED_CAP+1,have_c),7) for s in sigs]
    buy = os.environ.get('BTBG_BUY')
    if buy:
        # --buy: gold may only go on these characters; everyone else stays as owned (or free), and unowned limited
        # characters outside the list are left out.
        allowed = set(buy.split(','))
        out = [(n,c,s) for n,c,s in out if n in allowed or account_cost(n,c,s)==0]
    return out


def setup(account,tsaritsa_c6,unown=(),limited_cap=None,roster=None):
    """Switch carry_ladder (and gdu.characters' gold, which results record) to the chosen mode. Runs in every worker too."""
    MODE.update(account=account,tsaritsa_c6=tsaritsa_c6,roster=None)
    if limited_cap is not None:
        A.LIMITED_CAP = limited_cap
    if tsaritsa_c6 and not account:
        # carry_ladder caps on-field Tsaritsa at C5; allow C6 now that it's modelled.
        _opts = L.options
        L.options = lambda carry,name:[(name,c,s) for c in range(7) for s in (False,True)] if carry=='Tsaritsa' and name=='Tsaritsa' else _opts(carry,name)
    if account:
        if roster is None:
            roster = gdu.owned.characters()
        MODE['roster'] = {n: state for n, state in roster.items() if n not in unown}
        if unown:
            # A character treated as a new pull gets talent level 10, like any new pull (gdu.rotation talent_levels).
            _talents = gdu.owned.talents
            gdu.owned.talents = lambda:{n:t for n,t in _talents().items() if n not in unown}
        # A Burst cadence needs the Energy for it (Scenario.require_bursts); BTBG_ALLOW_MISSED=1 restores the old scoring.
        L.SC = replace(BASELINE,account=True,free_beams=True,name='best_team_by_gold_account',
                       require_bursts=not os.environ.get('BTBG_ALLOW_MISSED'))
        L.options = account_options
        # Owned constellations replace Generic's partner rule; the player's own Valeriy rule applies instead.
        L.legal = A.valeriy_allowed
        L.char_gold = account_cost
        gdu.characters.char_gold = account_cost
        L.weapons_for = lambda name,sig,allow_battle_pass=True:account_weapons(name,sig,L.SC)


def worker_init(account,tsaritsa_c6,unown,limited_cap=None,roster=None):
    lower_priority()
    setup(account,tsaritsa_c6,unown,limited_cap,roster)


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


def upgraded(m, plan, gear, carry, gold):
    """One-gold upgrades of a saved build (members m), each with the build's gear and plan; the signature is swapped in
    when that is the upgrade. Partner constellations (Valeriy, Alyosha) follow the Generic rule in Generic mode; Account
    mode keeps the owned constellations."""
    by_name = dict(zip((n for n,_,_ in m), gear)) if gear is not None else None
    out = []
    for u in upgrades(tuple(m), lambda n: L.options(carry, n), lambda x: L.gold_of([x])):
        if not MODE['account']:
            u = with_partner_cons(u)
        u = tuple(sorted(tuple(x) for x in u))
        if L.gold_of(u) != gold or not ok(u, carry) or not carried_by(u, plan, carry):
            continue
        g = None
        if by_name is not None:
            old = {n: s for n,_,s in m}
            g = []
            for n,_,s in u:
                x = dict(by_name[n])
                if s and not old[n]:
                    x['weapon'] = signature_of(n)
                g.append(x)
        out.append((u, plan, g))
    return out


def account_gear_ok(members, gear):
    """Check that each member has usable saved gear and that the account has enough copies of its weapons."""
    from gdu.data import artifacts
    from gdu.evaluate import Gear
    from gdu.optimizer import normalize_gear, weapon_room

    if not isinstance(gear, (list, tuple)) or len(gear) != len(members):
        return False
    try:
        builds = [normalize_gear(Gear(**g)) for g in gear]
    except (AttributeError, TypeError, ValueError):
        return False
    sets = artifacts()['sets']
    for i, (name, _, signature) in enumerate(members):
        g = builds[i]
        if not isinstance(g.artifact_set, str) or g.artifact_set not in sets:
            return False
        if g.weapon not in account_weapons(name, signature, L.SC):
            return False
        if not weapon_room(g.weapon, builds, i, L.SC):
            return False
    return True


def seed_plan(carry, members, saved):
    """Fill defaults and ignore retired fields for scoring and refining the same saved plan."""
    plan = asdict(L.PLANS[carry](members))
    plan.update({key: value for key, value in saved.items() if key in plan})
    return plan


def rescore(job):
    """Score a seed in team order with the gear it will use in refinement."""
    lower_priority()
    from gdu.evaluate import Gear
    from gdu.optimizer import FightContext,normalize_gear
    from gdu.rotation import Plan
    carry, members, plan, gear = job
    ms = L.team_of(members)
    try:
        p = Plan(**seed_plan(carry, ms, plan))
        if gear is None:
            return L.best_start(carry, ms, L.SC, p)[0]
        builds = [normalize_gear(Gear(**g)) for g in gear]
        return FightContext(ms, p, L.SC).dps(builds)
    except Exception:
        return 0.


def seeds(carry, gold, pool=None):
    """Earlier best builds for this carry at this budget, plus one-gold upgrades of the best builds one gold cheaper, as
    (members, plan, gear). With pool, both kinds are re-scored under today's engine before the best are kept (up to 3 builds
    each of 40 teams at this budget and 24 one gold cheaper), since saved scores from before a data change can be far off.
    Account mode considers legal saved gear first for each team and uses the saved plan alone when no gear is usable."""
    files = glob.glob(str(ROOT/'results/unified/account_fi/**/targets.json'),recursive=True)+glob.glob(str(ROOT/'results/unified/team_check/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/tsaritsa_*/*.json'))+glob.glob(str(ROOT/'results/unified/carry_ladder/state*.json'))
    files += glob.glob(str(ROOT/'results/unified/v3_7252/targets_*.json')) + glob.glob(str(ROOT/'results/unified/best_team_by_gold/targets_*.json'))  # earlier runs: re-refining them is cheap
    rows = []
    account = MODE['account']
    for f in sorted(files) if account else files:
        try:
            d = json.load(open(f))
        except Exception:
            continue
        for r in (d.values() if isinstance(d,dict) else d):
            if not isinstance(r,dict) or 'members' not in r or 'gear' not in r or 'plan' not in r:
                continue
            raw = tuple(tuple(x) for x in r['members'])
            m = tuple(sorted(raw))
            try:
                if L.gold_of(m) not in (gold, gold-1) or not ok(m, carry) or not carried_by(m, r['plan'], carry):
                    continue
            except Exception:
                continue
            gear = r['gear']
            if isinstance(gear, list) and len(gear) == len(m):
                gear = [g for _, g in sorted(zip(raw, gear), key=lambda pair: pair[0])]
            else:
                gear = None
            if account and (not SEED_GEAR or not account_gear_ok(m, gear)):
                gear = None
            if account or gear is not None:
                rows.append((r['dps'], m, r['plan'], gear))
    # Keep legal gear ahead of plan-only seeds before capping teams and variants for the re-score.
    exact,cheaper = {},{}
    for _, m, plan, gear in sorted(rows, key=lambda row: (row[3] is None, -row[0])):
        bucket = exact if L.gold_of(m) == gold else cheaper
        builds = bucket.setdefault(m, [])
        if gear is None and builds and builds[0][2] is not None:
            continue
        if len(builds) < 3:
            builds.append((m, plan, gear))

    def ranked(bucket,teams):
        flat = [b for builds in list(bucket.values())[:teams] for b in builds]
        if pool is None or not flat:
            return [builds[0] for builds in bucket.values()]
        now = list(pool.map(rescore, [(carry, m, p, g) for m, p, g in flat]))
        out = {}
        for _, build in sorted(zip(now, flat), key=lambda pair: -pair[0]):
            out.setdefault(build[0], build)
        return list(out.values())

    exact = ranked(exact,40)
    parents = ranked(cheaper,24)
    ups = {}
    for m, plan, gear in parents[:4]:
        for child, child_plan, child_gear in upgraded(m, plan, gear, carry, gold):
            if account and not account_gear_ok(child, child_gear):
                child_gear = None
            if child not in ups or (ups[child][2] is None and child_gear is not None):
                ups[child] = (child, child_plan, child_gear)
    exact_seeds = exact[:8]
    upgrade_seeds = list(ups.values())[:16]
    if not account:
        return exact_seeds + upgrade_seeds
    out = {m: (m, plan, gear) for m, plan, gear in exact_seeds}
    for m, plan, gear in upgrade_seeds:
        # A cheaper parent should not replace gear that was already refined on this exact allocation.
        if m not in out or (out[m][2] is None and gear is not None):
            out[m] = (m, plan, gear)
    return list(out.values())


def all_teams(carry,golds=None):
    """Legal protected teams for this carry in the current mode, grouped by gold (only the given golds, if any)."""
    by_gold = {}
    for m in L.allocations(carry,golds if golds is not None else range(100)):
        if ok(m):
            by_gold.setdefault(L.gold_of(m),[]).append(m)
    return by_gold


def search_level(pool,a,rng,carry,gold,allocs,file):
    """One carry at one gold level. Returns the saved records."""
    t0 = time.time()
    left = lambda:a.minutes-(time.time()-t0)/60
    state = {}
    def keep(m,rec,label):
        k = str(m)
        if k not in state or rec['dps']>state[k]['dps']+.5:
            rec['mode'] = 'account' if a.account else 'generic'
            rec['gold_level'] = gold
            state[k] = rec
            write_json_atomic(file, state)
            print(f"  {label} {L.Allocation(tuple(m)).label()}: {rec['dps']:,.0f}",flush=True)
    if a.update:
        # Update mode: no screen. The earlier best builds at this budget and the one-gold upgrades of the cheaper
        # level's best (re-scored under today's engine by seeds()) are refined, then restarts run as usual.
        graded = []
        print(f'{carry} {gold}g: update mode, no screen',flush=True)
    else:
        print(f'{carry} {gold}g: {len(allocs)} legal protected teams',flush=True)
        scored = sorted(pool.map(L.quick,[(carry,m) for m in shortlist(carry,allocs,pool)],chunksize=25),key=lambda x:-x[0])
        lead = within(scored,groups=lambda m:tuple(n for n,_,_ in m),limit=a.grid)
        graded = sorted(pool.map(L.grid,[(carry,m) for _,m in lead],chunksize=2),key=lambda x:-x[0])
    jobs = {str(m):(carry,m,plan,None) for _,m,plan in graded[:a.refine]}
    for m,plan,gear in seeds(carry,gold,pool):
        ms = L.team_of(m)
        job = (carry, m, seed_plan(carry, ms, plan), gear)
        key = str(m)
        if job != jobs.get(key):
            jobs[key + '#seed'] = job
    print(f'{carry} {gold}g: graded {len(graded)}, refining {len(jobs)} ({time.time()-t0:.0f}s)',flush=True)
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
            if state:
                plateau.record(carry,max(r['dps'] for r in state.values()))
            j = pick()
            if j:
                running.add(pool.submit(L.ils,j))
    top = sorted(state.values(),key=lambda r:-r['dps'])[:5]
    print(f'{carry} {gold}g: done in {time.time()-t0:.0f}s, {steps} restarts. Top:',flush=True)
    for r in top:
        print(f"    {r['dps']:>9,.0f}  {L.Allocation(tuple(tuple(x) for x in r['members'])).label()}",flush=True)
    return state


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--carries',default='Sandrone,Vesna,Tsaritsa')
    p.add_argument('--account',action='store_true',help='Account mode: your GOOD import; gold is only the extra over what you own')
    p.add_argument('--unown',default='',help='Account mode: comma-separated characters to treat as not owned (new pulls), e.g. Mitya,Tsaritsa')
    p.add_argument('--gold',default='8',help="exact gold (default 8), or 'max' for the most a team can cost, then down to --min-gold")
    p.add_argument('--limited-cap',type=int,default=None,choices=range(7),help='Account mode: highest constellation for limited characters (default: gdu.account.LIMITED_CAP, C2)')
    p.add_argument('--min-gold',type=int,default=None,help='lowest level when going down (default: --gold itself; with --gold max, 0 in Account, 1 in Generic)')
    p.add_argument('--minutes',type=float,default=14.,help='time cap per carry and gold level')
    p.add_argument('--grid',type=int,default=40)
    p.add_argument('--refine',type=int,default=8)
    p.add_argument('--tsaritsa-c6',action='store_true')
    p.add_argument('--suffix',default='')
    p.add_argument('--ban',default='',help='comma-separated characters to leave out, e.g. Odette')
    p.add_argument('--buy',default='',help='Account mode: gold may only go on these characters, e.g. Tsaritsa,Sandrone')
    p.add_argument('--update',action='store_true',help='skip the screen: refine earlier best builds and upgrades of the cheaper level only')
    p.add_argument('--patience',type=int,default=24,help='stop restarts after this many in a row with no gain of 0.1%% (search_pruning.Plateau)')
    a = p.parse_args()
    if a.gold!='max' and not a.gold.isdigit():
        p.error("--gold must be a whole number or 'max'")
    unown = tuple(x for x in a.unown.split(',') if x)
    if unown and not a.account:
        p.error('--unown only applies with --account')
    if a.limited_cap is not None and not a.account:
        p.error('--limited-cap only applies with --account')
    BANNED.update(x for x in a.ban.split(',') if x)
    if a.buy:
        if not a.account:
            p.error('--buy only applies with --account')
        os.environ['BTBG_BUY'] = a.buy   # read by account_options here and in every worker
    setup(a.account,a.tsaritsa_c6,unown,a.limited_cap)
    lower_priority()
    rng = random.Random(20261116)
    OUT.mkdir(parents=True,exist_ok=True)
    if a.account:
        print(f"Account mode: {len(MODE['roster'])} owned characters (limited cap C{A.LIMITED_CAP}"+(', on-field Tsaritsa to C6' if a.tsaritsa_c6 else '')+')'+(f"; treated as not owned: {', '.join(unown)}" if unown else ''),flush=True)
    summary = []
    worker_args = (a.account, a.tsaritsa_c6, unown, a.limited_cap, MODE['roster'])
    with ProcessPoolExecutor(8,initializer=worker_init,initargs=worker_args) as pool:
        for carry in a.carries.split(','):
            many = a.gold=='max' or (a.min_gold is not None and a.min_gold!=int(a.gold))
            if many:
                teams = all_teams(carry)
                if not teams:
                    print(f'{carry}: no legal protected team in this mode',flush=True)
                    continue
                print(f"{carry}: costs run {min(teams)}-{max(teams)} gold; teams per level "+', '.join(f'{g}g:{len(teams[g])}' for g in sorted(teams,reverse=True)),flush=True)
                top_gold = max(teams) if a.gold=='max' else int(a.gold)
                bottom = a.min_gold if a.min_gold is not None else (0 if a.account else 1)
            else:
                top_gold = bottom = int(a.gold)
                teams = all_teams(carry,{top_gold})
            levels = [g for g in range(bottom,top_gold+1) if teams.get(g)]
            if not levels:
                print(f'{carry}: no legal protected team between {bottom} and {top_gold} gold',flush=True)
                continue
            if many:
                print(f'{carry}: searching {levels[0]} up to {levels[-1]} gold, up to {a.minutes:g} min each',flush=True)
            for gold in levels:
                tag = ('_account' if a.account else '')+(f'_{gold}g' if (many or a.account) else '')
                state = search_level(pool,a,rng,carry,gold,teams[gold],OUT/f'targets_{carry}{tag}{a.suffix}.json')
                if state:
                    best = max(state.values(),key=lambda r:r['dps'])
                    summary.append((carry,gold,best['dps'],L.Allocation(tuple(tuple(x) for x in best['members'])).label()))
    if summary:
        print('\nBest per level:',flush=True)
        for carry,gold,dps,label in sorted(summary,key=lambda x:-x[2]):
            print(f'  {carry:<9} {gold:>2}g  {dps:>9,.0f}  {label}',flush=True)
