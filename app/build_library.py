"""Builds the app's team library: the best saved build for every team the project has ever scored.

Walks every saved build in results/unified (historical copies and rescore copies excluded), rescores it under the
current engine with the account's weapons (a weapon you don't own is swapped for the best one you do; such builds are
marked 'adapted'), and keeps the best build per team state (characters, constellations,
signatures). Saved files store gear in either member order, so both pairings are tried and the best legal one kept.

Run it again after the engine or data change (the app shows the library's date):

    python app/build_library.py
"""
import glob, json, sys, time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src')]
R = ROOT / 'results/unified'
OUT = ROOT / 'app/data/library.json'
SKIP = ('historical', 'epochal_offfield')


def collect():
    from gdu.constants import ELEMENT
    seen = {}
    for f in glob.glob(str(R / '**/*.json'), recursive=True):
        if any(x in f for x in SKIP):
            continue
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        stack = [d]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                ms = x.get('members')
                if isinstance(ms, list) and len(ms) == 4 and isinstance(x.get('gear'), list) and len(x['gear']) == 4 and isinstance(x.get('plan'), dict):
                    if all(isinstance(m, list) and len(m) == 3 and m[0] in ELEMENT for m in ms):
                        key = json.dumps([ms, x['gear'], x['plan']], sort_keys=True)
                        seen.setdefault(key, dict(members=ms, gear=x['gear'], plan=x['plan']))
                stack += list(x.values())
            elif isinstance(x, list):
                stack += x
    return list(seen.values())


def score(r):
    from gdu.evaluate import Gear
    from gdu.optimizer import FightContext, normalize_gear, weapon_room
    from gdu.rotation import BASELINE, Member, Plan
    from gdu.weapons import account_weapons
    sc = replace(BASELINE, account=True, free_beams=True, name='account')
    try:
        plan = Plan(**{k: v for k, v in r['plan'].items() if k in Plan.__dataclass_fields__})
    except Exception:
        return None
    best = None
    orders = [r['members']]
    sorted_members = sorted(r['members'], key=lambda m: m[0])
    if sorted_members != r['members']:
        orders.append(sorted_members)
    for order in orders:
        pairs = sorted(zip(order, r['gear']), key=lambda p: p[0][0])
        try:
            mem = [Member(*m) for m, _ in pairs]
            gear = [normalize_gear(Gear(**g)) for _, g in pairs]
            ctx = FightContext(mem, plan, sc)
            adapted = False
            # A weapon you can't use (not owned, or more copies than you own) is swapped for the best one you can,
            # one member at a time, keeping the rest of the build. Such builds are marked 'adapted'.
            for i, m in enumerate(mem):
                legal = account_weapons(m.name, m.signature, sc)
                if gear[i].weapon in legal and weapon_room(gear[i].weapon, gear, i, sc):
                    continue
                options = []
                for w in legal:
                    trial = list(gear)
                    trial[i] = replace(gear[i], weapon=w)
                    if weapon_room(w, trial, i, sc):
                        options.append((ctx.dps(trial), trial))
                if not options:
                    raise ValueError('no legal weapon')
                gear = max(options, key=lambda o: o[0])[1]
                adapted = True
            v = ctx.dps(gear)
        except Exception:
            continue
        if best is None or v > best[0]:
            best = (v, [[m.name, m.cons, m.signature] for m in mem], [g.__dict__ for g in gear], adapted)
    if best is None:
        return None
    out = dict(dps=best[0], members=best[1], gear=best[2], plan=r['plan'])
    if best[3]:
        out['adapted'] = True
    return out


if __name__ == '__main__':
    from gdu.unified_pipeline import lower_priority
    t0 = time.time()
    builds = collect()
    print('saved builds', len(builds), flush=True)
    best = {}
    with ProcessPoolExecutor(8, initializer=lower_priority) as pool:
        for i, x in enumerate(pool.map(score, builds, chunksize=16)):
            if x:
                k = '|'.join(f'{n}:{c}:{int(s)}' for n, c, s in x['members'])
                if k not in best or x['dps'] > best[k]['dps']:
                    best[k] = x
            if i % 2000 == 0:
                print(f'{i}/{len(builds)} scored, {len(best)} teams, {time.time()-t0:.0f}s', flush=True)
    from gdu.data import write_json_atomic
    OUT.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(OUT, dict(built=time.strftime('%Y-%m-%d %H:%M'), teams=best))
    print('teams', len(best), 'written to', OUT, f'in {time.time()-t0:.0f}s')
