"""Re-score saved builds across a kit-data change without re-searching (first used for the 7.3 beta V4, 2026-11-23).

Only builds the change can touch are scored, twice on the same gear and rotation: once before the data edit, once after.
Their stored dps then becomes stored x after / before, and the old value is kept as dps_<tag>_before. Everything else is
left alone. This takes minutes where a re-search takes an hour; refine the few builds that matter afterwards.

    python scripts/rescore_data_change.py before --tag v4      # with the old data
    (edit data/unified/...)
    python scripts/rescore_data_change.py after  --tag v4      # with the new data
    python scripts/rescore_data_change.py apply  --tag v4      # write the new dps into the saved files (backups first)

Builds in scope (V4; see in_scope for later tags): Tsaritsa on field (Blessing of Honor), anyone holding Silverdawn, Danica C2+ on field.
Files: app/data/library.json, app/data/my_builds.json, app/data/generic_ladder.json (best build per level), results/unified/tsaritsa_main_account/teams.json and
results/unified/v3_7252/targets_*.json. Scores go to results/unified/data_change_<tag>/.
"""
import argparse,glob,json,shutil,sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'app'),str(ROOT/'src')]


def in_scope(b,tag=''):
    names = {m[0]:m for m in b['members']}
    p = b.get('plan',{})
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


def sources(tag=''):
    """(file, key, build) for every saved build in scope. key is a dict key or a list index."""
    out = []
    for f in [ROOT/'app/data/library.json',ROOT/'app/data/my_builds.json']:
        if not f.exists():
            continue
        d = json.loads(f.read_text(encoding='utf-8'))
        d = d['teams'] if 'teams' in d else d
        out += [(str(f),k,b) for k,b in d.items() if in_scope(b,tag)]
    f = ROOT/'results/unified/tsaritsa_main_account/teams.json'
    if f.exists():
        for i,(v,m,g,p) in enumerate(json.loads(f.read_text(encoding='utf-8'))):
            b = dict(dps=v,members=m,gear=g,plan=p)
            if in_scope(b,tag):
                out.append((str(f),i,b))
    for f in glob.glob(str(ROOT/'results/unified/v3_7252/targets_*.json')):
        d = json.loads(Path(f).read_text(encoding='utf-8'))
        out += [(f,k,b) for k,b in d.items() if isinstance(b,dict) and 'gear' in b and in_scope(b,tag)]
    # The shipped Generic ladder: each carry's best build per gold level (runners-up keep no gear, so they stay as saved).
    f = ROOT/'app/data/generic_ladder.json'
    if f.exists():
        d = json.loads(f.read_text(encoding='utf-8'))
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


def score(job):
    from gdu.unified_pipeline import lower_priority
    lower_priority()
    import engine as E
    from dataclasses import replace
    from gdu.optimizer import FightContext
    from gdu.rotation import Scenario
    f,k,b = job
    try:
        mem,plan,gear = E._ctx_gear(b)
        sc = E.scenario_of(b)
        if isinstance(b.get('scenario'),dict):
            s = b['scenario']
            sc = Scenario(**{x:(tuple(v) if isinstance(v,list) else v) for x,v in s.items() if x in Scenario.__dataclass_fields__})
        return f'{f}::{k}',FightContext(mem,plan,sc).dps(gear)
    except Exception as e:
        return f'{f}::{k}',None


if __name__=='__main__':
    from gdu.unified_pipeline import lower_priority
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=('before','after','apply'))
    ap.add_argument('--tag',required=True)
    ap.add_argument('--workers',type=int,default=8,help='worker processes (1 runs in this process)')
    ap.add_argument('--only',default='',help='only saved files whose path contains this text, e.g. generic_ladder')
    a = ap.parse_args()
    out = ROOT/f'results/unified/data_change_{a.tag}'
    out.mkdir(parents=True,exist_ok=True)
    jobs = [j for j in sources(a.tag) if a.only in j[0]]
    print(len(jobs),'builds in scope',flush=True)
    if a.mode in ('before','after'):
        if a.workers<=1:
            res = dict(score(j) for j in jobs)
        else:
            with ProcessPoolExecutor(a.workers,initializer=lower_priority) as pool:
                res = dict(pool.map(score,jobs,chunksize=8))
        (out/f'{a.mode}.json').write_text(json.dumps(res),encoding='utf-8')
        print(a.mode,sum(v is not None for v in res.values()),'scored')
    else:
        before = json.loads((out/'before.json').read_text())
        after = json.loads((out/'after.json').read_text())
        files = {}
        for f,k,b in jobs:
            files.setdefault(f,[]).append(k)
        changes = []
        for f,keys in files.items():
            p = Path(f)
            shutil.copy(p,str(p)+f'.bak_{a.tag}')
            d = json.loads(p.read_text(encoding='utf-8'))
            table = d['teams'] if isinstance(d,dict) and 'teams' in d else d
            for k in keys:
                key = f'{f}::{k}'
                b0,b1 = before.get(key),after.get(key)
                if not b0 or not b1:
                    continue
                r = b1/b0
                if isinstance(table,list):
                    table[k][0] *= r
                else:
                    row = entry(table,k)
                    row[f'dps_{a.tag}_before'] = row.get(f'dps_{a.tag}_before',row['dps'])
                    row['dps'] *= r
                changes.append((r-1,key))
            if isinstance(table,list):
                table.sort(key=lambda x:-x[0])
            p.write_text(json.dumps(d,indent=1) if isinstance(d,list) else json.dumps(d),encoding='utf-8')
        changes.sort()
        (out/'changes.json').write_text(json.dumps(changes,indent=1),encoding='utf-8')
        print(f'applied to {len(changes)} builds; change {changes[0][0]:+.1%} to {changes[-1][0]:+.1%}, median {changes[len(changes)//2][0]:+.1%}')
