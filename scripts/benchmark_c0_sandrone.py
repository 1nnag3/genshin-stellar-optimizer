"""Benchmark C0 Sandrone's Generic screen on shipped data. Print CSV without reading or writing account files.

Run python scripts/benchmark_c0_sandrone.py on each revision. Use --refine for a smaller
set of complete screen-and-refine runs. Use the same script in the baseline checkout.
"""
import argparse
import csv
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from itertools import product
from pathlib import Path
from statistics import median
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import optimizer
from gdu.characters import Allocation
from gdu.rotation import BASELINE
from gdu.unified_pipeline import lower_priority


SUPPORTS = (
    'Yae1 Odette0 Diona6', 'Odette0 Danica0 Tsaritsa0', 'Yae1 Danica0 Tsaritsa0',
    'Odette0 Mitya0 Diona6', 'Odette2 Alyosha6 Yae1', 'Odette2 Vody2 Yae1',
    'Yae2 Sucrose6 Diona6', 'Odette0 Yae1 Qiqi2', 'Odette2 Danica2 Tsaritsa2',
    'Odette0 Mitya2 Escoffier0', 'Yae1 Danica0 Tsaritsa2', 'Odette0 Alyosha2 Tsaritsa0',
    'Yae1 Qiqi2 Sucrose6', 'Danica2 Mitya2 Diona6', 'Odette2 Yae1 Escoffier0',
    'Yae1 Shenhe0 Diona6',
)


def measure(job):
    team, signature, strict, full, refine, repeat = job
    members = [('Sandrone', 0, signature)]
    members.extend((s[:-1], int(s[-1]), False) for s in team.split())
    alloc = Allocation(tuple(sorted(members)))
    scenario = replace(BASELINE, free_beams=True, start_full_energy=full, require_bursts=strict)
    elapsed = []
    for _ in range(repeat):
        optimizer._timeline.cache_clear()
        start = perf_counter()
        seed, alternate = optimizer.screen(alloc, scenario=scenario)
        result = optimizer.refine(alloc, seed, scenario) if refine else seed
        elapsed.append(perf_counter() - start)
    ev = optimizer.FightContext(alloc.as_members(), result.plan, scenario).ev(result.gear)
    if abs(ev.dps(result.gear) - result.dps) > 1e-6:
        raise ValueError(f'{alloc.label()} did not replay')
    return (team, signature, strict, full, seed.dps, alternate.dps, result.dps, median(elapsed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refine', action='store_true')
    parser.add_argument('--repeat', type=int, default=1)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    flags = (False, True)
    cases = product(SUPPORTS, flags, flags, flags)
    if args.refine:
        # One zero-energy fight per team. Cover both weapons and both ER policies.
        cases = ((team, i % 2 == 0, i % 4 >= 2, False) for i, team in enumerate(SUPPORTS))
    jobs = [(*case, args.refine, args.repeat) for case in cases]
    out = csv.writer(sys.stdout)
    out.writerow(('supports', 'signature', 'strict', 'full', 'screen', 'alternate', 'dps', 'seconds'))
    with ProcessPoolExecutor(max_workers=8, initializer=lower_priority) as pool:
        out.writerows(pool.map(measure, jobs))


if __name__ == '__main__':
    main()
