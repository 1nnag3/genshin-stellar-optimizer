"""Mizuki Stellar Swirl teams: the best team per gold level, in Generic mode and in Account mode.

Mizuki holds the field in Dreamdrifter (gdu.kits.mizuki, plan carry_mode 'Mizuki'); the team is gdu.account.compositions('Mizuki'):
an off-field Stellar Swirl enabler (Odette or Cryo Traveler) plus two of the Cryo, Anemo and Hydro supports.

- Generic: scripts/carry_ladder.py's rules (nothing owned, Mizuki C0 with her signature at 1 gold, free four-stars fixed).
- Account: the imported roster (gdu.owned; app/data/account.json), extra gold over it, limited characters capped at C2,
  owned weapons only (gdu.weapons.account_weapons).

Every legal team is scored on starting gear, then the best few per gold level are refined (gear and rotation). Eight worker
processes at below-normal priority. Search-limited: the per-level refine keeps only the best screened teams.
Writes results/unified/mizuki_ssw/<mode>.json (best rows per gold level with gear and plan).

    python scripts/mizuki_ssw.py --mode generic --gold 0-8
    python scripts/mizuki_ssw.py --mode account --gold 0-4
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[name] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))
from gdu.account import allocations_at, compositions, has_protection
from gdu.characters import Allocation
from gdu.evaluate import Gear
from gdu.optimizer import FightContext, _result, initial_gear, normalize_gear, refine
from gdu.rotation import BASELINE, Plan, mizuki_plan
from gdu.unified_pipeline import lower_priority
from gdu.weapons import account_weapons

OUT = ROOT / 'results/unified/mizuki_ssw'
GENERIC = replace(BASELINE, free_beams=True, name='mizuki_generic')
ACCOUNT = replace(BASELINE, account=True, free_beams=True, name='mizuki_account')


def golds(text):
    lo, _, hi = text.partition('-')
    return list(range(int(lo), int(hi or lo) + 1))


def generic_options(name):
    """One character's Generic states: the free characters at carry_ladder's fixed constellations, Mizuki C0 with or
    without her signature, limited characters C0-C6 with or without theirs."""
    from carry_ladder import FREE
    if name == 'Mizuki':
        return [(name, 0, False), (name, 0, True)]
    if name in FREE:
        return [(name, FREE[name], False)]
    return [(name, c, s) for c in range(7) for s in (False, True)]


def generic_teams(levels):
    from itertools import product
    from gdu.account import partner_rule_ok
    from gdu.characters import char_gold
    for trio in compositions('Mizuki'):
        for picks in product(*(generic_options(n) for n in sorted(('Mizuki',) + trio))):
            gold = sum(char_gold(*p) for p in picks)
            if gold in levels and partner_rule_ok(picks):
                yield gold, tuple(sorted(picks))


def account_teams(levels):
    for trio in compositions('Mizuki'):
        if not has_protection(('Mizuki',) + trio):
            continue
        for g in levels:
            for alloc in allocations_at('Mizuki', trio, g):
                yield g, tuple(sorted(alloc.members))


def start_gear(ctx, account):
    """Starting gear; in Account mode every weapon is one the account owns (or a signature the plan buys), each used once."""
    gear = initial_gear(ctx)
    if not account:
        return gear
    used = []
    for m, g in zip(ctx.members, gear):
        pool = [w for w in account_weapons(m.name, m.signature, ctx.scenario) if w not in used] or account_weapons(m.name, m.signature, ctx.scenario)
        if g.weapon not in pool:
            g.weapon = pool[0]
        used.append(g.weapon)
    return [normalize_gear(g) for g in gear]


def screen(job):
    lower_priority()
    mode, gold, members = job
    sc = ACCOUNT if mode == 'account' else GENERIC
    alloc = Allocation(members)
    mem = alloc.as_members()
    ctx = FightContext(mem, mizuki_plan(mem), sc)
    return gold, members, ctx.dps(start_gear(ctx, mode == 'account'))


def refine_job(job):
    lower_priority()
    mode, gold, members = job
    sc = ACCOUNT if mode == 'account' else GENERIC
    alloc = Allocation(members)
    mem = alloc.as_members()
    ctx = FightContext(mem, mizuki_plan(mem), sc)
    seed = _result(alloc, ctx, start_gear(ctx, mode == 'account'), 'screen')
    r = refine(alloc, seed, sc, deep=False)
    if r.dps < seed.dps:
        r = seed
    per = dict(zip(ctx.names, FightContext(mem, r.plan, sc).ev(r.gear).character_damage(r.gear).sum(axis=1) / sc.fight_seconds))
    return dict(gold=gold, members=[list(m) for m in members], dps=r.dps, per_character={k: float(v) for k, v in per.items()},
                gear=[asdict(g) for g in r.gear], plan=asdict(r.plan), mode=mode)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('generic', 'account'), default='generic')
    ap.add_argument('--gold', default='0-8')
    ap.add_argument('--refine', type=int, default=4, help='teams refined per gold level')
    ap.add_argument('--workers', type=int, default=8)
    args = ap.parse_args()
    levels = golds(args.gold)
    teams = list(generic_teams(levels) if args.mode == 'generic' else account_teams(levels))
    print(f'{len(teams)} teams', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(args.workers, initializer=lower_priority) as pool:
        screened = list(pool.map(screen, [(args.mode, g, m) for g, m in teams], chunksize=8))
        print(f'screened in {time.time() - t0:.0f} s', flush=True)
        jobs = []
        for g in levels:
            rows = sorted((r for r in screened if r[0] == g), key=lambda r: -r[2])[:args.refine]
            jobs += [(args.mode, g, m) for _, m, _ in rows]
        refined = list(pool.map(refine_job, jobs))
    print(f'refined in {time.time() - t0:.0f} s', flush=True)
    out = {}
    for g in levels:
        rows = sorted((r for r in refined if r['gold'] == g), key=lambda r: -r['dps'])
        out[str(g)] = rows
        if rows:
            print(g, round(rows[0]['dps']), rows[0]['members'], flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{args.mode}.json').write_text(json.dumps(dict(mode=args.mode, built=time.strftime('%Y-%m-%d %H:%M'), levels=out), indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
