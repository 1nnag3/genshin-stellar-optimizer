"""Compare Generic theory search extensions on eight 120 s teams. Reads shipped data and prints CSV.

Run python scripts/benchmark_search_moves.py --repeat 3. No account data or files are written.
The same starting weapons, rotation, sweep and round budgets are used for each variant.
Run the common search once per repetition and time the extra passes on its finalist.
Variant times include the common baseline. Both uses the same Energy result as energy alone.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import optimizer as opt
from gdu.characters import Allocation
from gdu.rotation import BASELINE, default_plan, honor_plan, mitya_plan, mizuki_plan
from gdu.unified_pipeline import lower_priority


TEAMS = (
    ('Sandrone', default_plan, 'Alyosha6 Odette2 Sandrone0* Yae1'),
    ('SandroneC2', default_plan, 'Odette2 Sandrone2* Vody2* Yae1'),
    ('Vesna', default_plan, 'Faruzan6 Odette2 Vesna2* Vody2'),
    ('VesnaCMC', default_plan, 'CMC6 Faruzan6 Qiqi2 Vesna0*'),
    ('Honor', honor_plan, 'Alyosha6 Diona6 Odette2 Tsaritsa2*'),
    ('HonorYae', honor_plan, 'Diona6 Odette2 Tsaritsa0* Yae1'),
    ('Mitya', mitya_plan, 'CMC6 Mitya2* Odette2 Valeriy6'),
    ('Mizuki', mizuki_plan, 'Faruzan6 Mizuki0 Odette2 Vody2'),
)


def measure(job):
    index, args = job
    label, make_plan, team = TEAMS[index]
    entries = []
    for token in team.split():
        member = token.rstrip('*')
        entries.append((member[:-1], int(member[-1]), token.endswith('*')))
    alloc = Allocation(tuple(sorted(entries)))
    scenario = replace(BASELINE, require_bursts=True, boss=args.boss)
    members = alloc.as_members()
    ctx = opt.FightContext(members, make_plan(members), scenario)
    seed = opt._result(alloc, ctx, opt.initial_gear(ctx), 'seed')
    variants = ('baseline', 'energy', 'sets', 'both')
    elapsed = {variant: [] for variant in variants}
    scores = {}
    for repeat in range(args.repeat):
        opt._timeline.cache_clear()
        start = perf_counter()
        baseline = opt.refine(alloc, seed, scenario, deep=args.deep, fixed_weapons=True,
                              sweeps=args.sweeps, max_rounds=args.rounds,
                              energy_search=False, set_handoffs=False)
        elapsed['baseline'].append(perf_counter() - start)
        results = {'baseline': baseline}
        # Time the added work with cold timeline caches in both independent arms.
        for variant in ('energy', 'sets', 'both'):
            opt._timeline.cache_clear()
            parent = 'energy' if variant == 'both' else 'baseline'
            start = perf_counter()
            if variant == 'energy':
                result = opt._energy_pass(alloc, baseline, scenario, 'high')
            else:
                result = opt._set_pass(alloc, results[parent], scenario, 'high', None)
            elapsed[variant].append(elapsed[parent][-1] + (perf_counter() - start))
            results[variant] = result

        for variant, result in results.items():
            check = opt.FightContext(members, result.plan, scenario).ev(result.gear)
            if abs(result.dps - check.dps(result.gear)) > 1e-6:
                raise RuntimeError(f'{label} did not replay')
            if scores.setdefault(variant, result.dps) != result.dps:
                raise RuntimeError(f'{label} was nondeterministic')
    for variant in variants:
        if scores[variant] < scores['baseline']:
            raise RuntimeError(f'{label} lost score in {variant}')
    return [label, *(round(scores[k], 2) for k in variants), *(round(median(elapsed[k]), 4) for k in variants)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=1)
    parser.add_argument('--sweeps', type=int, default=1)
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--deep', action='store_true')
    parser.add_argument('--boss', default='')
    args = parser.parse_args()
    if min(args.rounds, args.sweeps, args.repeat) < 1:
        parser.error('rounds, sweeps and repeat must be positive')
    out = csv.writer(sys.stdout)
    out.writerow(['team', 'base', 'energy', 'sets', 'both', 'base_s', 'energy_s', 'sets_s', 'both_s'])
    with ProcessPoolExecutor(max_workers=8, initializer=lower_priority) as pool:
        out.writerows(pool.map(measure, [(i, args) for i in range(len(TEAMS))]))


if __name__ == '__main__':
    main()
