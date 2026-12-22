"""Re-score saved builds across a kit-data change without re-searching (first used for the 7.3 beta V4, 2026-11-23).

Only builds the change can touch are scored, twice on the same gear and rotation: once before the data edit, once after.
Their stored dps then becomes stored x after / before, and the old value is kept as dps_<tag>_before. Everything else is
left alone. This takes minutes where a re-search takes an hour; refine the few builds that matter afterwards.

    python scripts/rescore_data_change.py before --tag v4      # with the old data
    (edit data/unified/...)
    python scripts/rescore_data_change.py after  --tag v4      # with the new data
    python scripts/rescore_data_change.py apply  --tag v4      # write the new dps into the saved files (backups first)

Once a file has its backup (<file>.bak_<tag>), every mode reads the backup, which is the copy from before the first apply. So
'after' and 'apply' can be re-run after a later code fix without applying the change twice. With --retune-honor, 'after' also
re-tunes the Honor timing (honor_pre / honor_tail) of on-field Tsaritsa builds on their saved gear, and 'apply' writes the new
timing into the saved plan. Use it when a change moves the Honor Seal timing, which leaves the saved timing stale.

Builds in scope (V4; see in_scope for later tags): Tsaritsa on field (Blessing of Honor), anyone holding Silverdawn, Danica C2+ on field.
Files: data/account/library.json, data/account/my_builds.json, data/account/generic_ladder.json (best build per level), results/unified/tsaritsa_main_account/teams.json and
results/unified/v3_7252/targets_*.json. Scores go to results/unified/data_change_<tag>/.
"""
import argparse,glob,json,shutil,sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src')]


def in_scope(b,tag=''):
    names = {m[0]:m for m in b['members']}
    p = b.get('plan',{})
    if tag.startswith('live73'):
        if 'Tsaritsa' in names or 'Danica' in names:
            return True
        return any(
            g.get('weapon') in ('Silverdawn', 'Torrents of Spring', 'Blazing Lionfang')
            or g.get('artifact_set') == 'Starspark'
            for g in b['gear']
        )
    if tag.startswith('passives'):
        # Torrents of Spring needs its Electro effect, Sunny Morning Sleep-In needs a Swirl, Epochal Advent ignores Charged
        # Attacks (2026-12-06).
        return any(g.get('weapon') in ('Torrents of Spring','Sunny Morning Sleep-In') or g.get('artifact_set')=='Starspark'
                   for g in b['gear'])
    if tag=='v5':
        ts = names.get('Tsaritsa')
        if ts and ts[1]>=2 and p.get('tsaritsa_mode')=='honor':
            return True
        return any(g.get('weapon') in ('Blazing Lionfang','Torrents of Spring') for g in b['gear'])
    if 'Tsaritsa' in names and p.get('tsaritsa_mode')=='honor':
        return True
    if any(g.get('weapon')=='Silverdawn' for g in b['gear']):
        return True
    d = names.get('Danica')
    return bool(d and d[1]>=2 and p.get('danica_mode')=='battle')


def saved(f,tag):
    """The copy of saved file f to read: its pre-apply backup once that exists, otherwise the file itself."""
    backup = Path(f'{f}.bak_{tag}')
    return backup if tag and backup.exists() else Path(f)


def sources(tag=''):
    """(file, key, build) for every saved build in scope. key is a dict key or a list index."""
    out = []
    for f in [ROOT / 'data/account/library.json', ROOT / 'data/account/my_builds.json']:
        if not f.exists():
            continue
        d = json.loads(saved(f,tag).read_text(encoding='utf-8'))
        d = d['teams'] if 'teams' in d else d
        out += [(str(f),k,b) for k,b in d.items() if in_scope(b,tag)]
    f = ROOT/'results/unified/tsaritsa_main_account/teams.json'
    if f.exists():
        for i,(v,m,g,p) in enumerate(json.loads(saved(f,tag).read_text(encoding='utf-8'))):
            b = dict(dps=v,members=m,gear=g,plan=p)
            if in_scope(b,tag):
                out.append((str(f),i,b))
    for f in glob.glob(str(ROOT/'results/unified/v3_7252/targets_*.json')):
        d = json.loads(saved(f,tag).read_text(encoding='utf-8'))
        out += [(f,k,b) for k,b in d.items() if isinstance(b,dict) and 'gear' in b and in_scope(b,tag)]
    # The shipped Generic ladder: each carry's best build per gold level (runners-up keep no gear, so they stay as saved).
    f = ROOT / 'data/account/generic_ladder.json'
    if f.exists():
        d = json.loads(saved(f,tag).read_text(encoding='utf-8'))
        for carry,levels in d['carries'].items():
            for gold,b in levels.items():
                if isinstance(b,dict) and 'gear' in b and in_scope(b,tag):
                    out.append((str(f),f'{carry}/{gold}',dict(b,mode='generic')))
    return out


def entry(table,k):
    """The saved build for key k: a list row, a dict entry, or a Generic ladder 'carry/gold' entry."""
    if isinstance(table,dict) and 'carries' in table:
        carry,gold = k.split('/')
        return table['carries'][carry][gold]
    return table[k]


def honor_timing(mem,plan,sc,gear):
    """Best (dps, honor_pre, honor_tail) on fixed gear: the optimizer's Honor timing descent, from the saved timing and its
    own starting points. Gear isn't refitted, so the score stays comparable with the 'before' run."""
    from dataclasses import replace
    from gdu.optimizer import HONOR_STARTS,HONOR_STEPS,FightContext
    n = len(HONOR_STEPS)
    scores = {}

    def nearest(value):
        return min(range(n),key=lambda i: abs(HONOR_STEPS[i]-value))

    def value(point):
        if point not in scores:
            trial = replace(plan,honor_pre=HONOR_STEPS[point[0]],honor_tail=HONOR_STEPS[point[1]])
            scores[point] = FightContext(mem,trial,sc).dps(gear)
        return scores[point]

    starts = [(nearest(plan.honor_pre),nearest(plan.honor_tail))]
    starts += [(nearest(pre),nearest(tail)) for pre,tail in HONOR_STARTS]
    for current in starts:
        while True:
            i,j = current
            near = [(x,y) for x in range(max(0,i-2),min(n,i+3)) for y in range(max(0,j-2),min(n,j+3))]
            best = max(near,key=value)
            if value(best) <= value(current):
                break
            current = best
    saved_timing = FightContext(mem,plan,sc).dps(gear)
    best = max(scores,key=scores.get)
    if scores[best] <= saved_timing:
        return saved_timing,None
    return scores[best],[HONOR_STEPS[best[0]],HONOR_STEPS[best[1]]]


def score(job):
    """(key, dps, new Honor timing or None) for one saved build. job is (file, key, build, retune_honor)."""
    from gdu.unified_pipeline import lower_priority
    lower_priority()
    from gdu import planner as E
    from gdu.optimizer import FightContext,_on_field_honor
    from gdu.rotation import Scenario
    f,k,b,retune = job
    try:
        mem,plan,gear = E._ctx_gear(b)
        sc = E.scenario_of(b)
        if isinstance(b.get('scenario'),dict):
            s = b['scenario']
            sc = Scenario(**{x:(tuple(v) if isinstance(v,list) else v) for x,v in s.items() if x in Scenario.__dataclass_fields__})
        if retune and _on_field_honor(plan):
            dps,timing = honor_timing(mem,plan,sc,gear)
            return f'{f}::{k}',dps,timing
        return f'{f}::{k}',FightContext(mem,plan,sc).dps(gear),None
    except Exception as e:
        return f'{f}::{k}',None,None


if __name__=='__main__':
    from gdu.unified_pipeline import lower_priority
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=('before','after','apply'))
    ap.add_argument('--tag',required=True)
    ap.add_argument('--workers',type=int,default=8,help='worker processes (1 runs in this process)')
    ap.add_argument('--only',default='',help='only saved files whose path contains this text, e.g. generic_ladder')
    ap.add_argument('--skip',default='',help='leave out saved files whose path contains this text')
    ap.add_argument('--retune-honor',action='store_true',help="'after': also re-tune on-field Honor timing on the saved gear")
    a = ap.parse_args()
    out = ROOT/f'results/unified/data_change_{a.tag}'
    out.mkdir(parents=True,exist_ok=True)
    jobs = [j for j in sources(a.tag) if a.only in j[0] and not (a.skip and a.skip in j[0])]
    print(len(jobs),'builds in scope',flush=True)
    if a.mode in ('before','after'):
        work = [(f,k,b,a.retune_honor and a.mode=='after') for f,k,b in jobs]
        if a.workers<=1:
            rows = [score(j) for j in work]
        else:
            with ProcessPoolExecutor(a.workers,initializer=lower_priority) as pool:
                rows = list(pool.map(score,work,chunksize=4))
        res = {key:dps for key,dps,_ in rows}
        (out/f'{a.mode}.json').write_text(json.dumps(res),encoding='utf-8')
        if a.mode=='after':
            timing = {key:t for key,_,t in rows if t}
            (out/'after_timing.json').write_text(json.dumps(timing),encoding='utf-8')
            print(len(timing),'Honor timings re-tuned')
        print(a.mode,sum(v is not None for v in res.values()),'scored')
    else:
        before = json.loads((out/'before.json').read_text())
        after = json.loads((out/'after.json').read_text())
        timing_file = out/'after_timing.json'
        timing = json.loads(timing_file.read_text()) if timing_file.exists() else {}
        files = {}
        for f,k,b in jobs:
            files.setdefault(f,[]).append(k)
        changes = []
        for f,keys in files.items():
            p = Path(f)
            backup = Path(str(p)+f'.bak_{a.tag}')
            # Keep the first backup: it is the pre-apply copy, so a re-run starts from it rather than applying twice.
            if not backup.exists():
                shutil.copy(p,backup)
            d = json.loads(backup.read_text(encoding='utf-8'))
            table = d['teams'] if isinstance(d,dict) and 'teams' in d else d
            for k in keys:
                key = f'{f}::{k}'
                b0,b1 = before.get(key),after.get(key)
                if not b0 or not b1:
                    continue
                r = b1/b0
                if isinstance(table,list):
                    table[k][0] *= r
                    plan = table[k][3]
                else:
                    row = entry(table,k)
                    row[f'dps_{a.tag}_before'] = row.get(f'dps_{a.tag}_before',row['dps'])
                    row['dps'] *= r
                    plan = row['plan']
                if key in timing:
                    plan['honor_pre'],plan['honor_tail'] = timing[key]
                changes.append((r-1,key))
            if isinstance(table,list):
                table.sort(key=lambda x:-x[0])
            p.write_text(json.dumps(d,indent=1) if isinstance(d,list) else json.dumps(d),encoding='utf-8')
        changes.sort()
        (out/'changes.json').write_text(json.dumps(changes,indent=1),encoding='utf-8')
        print(f'applied to {len(changes)} builds; change {changes[0][0]:+.1%} to {changes[-1][0]:+.1%}, median {changes[len(changes)//2][0]:+.1%}')
