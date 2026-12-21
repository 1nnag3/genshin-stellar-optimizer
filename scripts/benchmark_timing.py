"""Compare Generic fixed-gear scores and replay times with and without timing checks.

Run python scripts/benchmark_timing.py from the repository root. Uses local kit
data and two synthetic lineups, prints to stdout, writes no results. To measure
the old evaluator, run this script in a previous checkout with --nominal-only.
"""
import argparse
import sys
from dataclasses import replace
from pathlib import Path
from statistics import median
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu.optimizer import FightContext, _timeline, initial_gear
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, default_plan
from gdu.unified_pipeline import lower_priority


def cases():
    """Hold gear and rotation fixed for all trials of each 120 s zero-Energy case."""
    for support, cons in [(Member('Alyosha', 6), 0), (Member('Vody', 2, True), 2)]:
        members = [Member('Odette', 2), Member('Sandrone', cons, True), support, Member('Yae', 1)]
        members.sort(key=lambda m: m.name)
        plan = default_plan(members)
        plan.q_every = {support.name: WHEN_AVAILABLE, 'Sandrone': WHEN_AVAILABLE, 'Yae': 0, 'Odette': 0}
        for boss in ('', 'Guardian'):
            scenario = replace(BASELINE, boss=boss)
            gear = initial_gear(FightContext(members, plan, scenario))
            yield f"{support.name} {boss or 'dummy'}", members, plan, scenario, gear


def benchmark(repeat, nominal_only):
    if not nominal_only:
        from gdu.robustness import verify_timing

    for name, members, plan, scenario, gear in cases():
        times = {False: [], True: []}
        for trial in range(repeat + 1):
            # Alternate order, discard the warmup and force fresh timelines for each measurement.
            modes = (False, True) if trial % 2 else (True, False)
            if nominal_only:
                modes = (False,)
            for check in modes:
                _timeline.cache_clear()
                start = perf_counter()
                ctx = FightContext(members, plan, scenario)
                if check:
                    report = verify_timing(ctx, gear)
                else:
                    baseline = ctx.ev(gear).dps(gear)
                if trial:
                    times[check].append(1000 * (perf_counter() - start))
            if not nominal_only and report.nominal.score != baseline:
                raise AssertionError(f'Nominal score changed in {name}')
        print(f'{name} baseline={baseline:.2f} time_ms={median(times[False]):.2f}')
        if not nominal_only:
            print(f'  verified median_ms={median(times[True]):.2f} mean={report.mean_score:.2f} '
                  f'worst={report.worst_score:.2f}')
            for sample in report.samples:
                print(f'  +{sample.delay_frames}f score={sample.score:.2f} raw_kill={sample.kill} '
                      f'misses={len(sample.misses)} unreliable_fav={len(sample.unreliable_favonius)}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeat', type=int, default=7)
    parser.add_argument('--nominal-only', action='store_true')
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    lower_priority()
    benchmark(args.repeat, args.nominal_only)
