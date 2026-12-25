"""Benchmark greedy vs top-score beam vs diverse beam search (#9) on Generic teams and bosses.

Compares all three methods from identical seeds at equal evaluation budgets and equal wall-clock
budgets, testing full refits first and ER shortlisting (#8) separately. Writes no files.

Run: python scripts/benchmark_beam_search.py --eval-budget 60 --time-budget 8.0 --boss Guardian
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from gdu import optimizer as opt
from gdu.beam_search import beam_search_rotations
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


def _alloc_from_spec(spec):
    entries = []
    for token in spec.split():
        member = token.rstrip('*')
        entries.append((member[:-1], int(member[-1]), token.endswith('*')))
    return Allocation(tuple(sorted(entries)))


def _run_team(job):
    index, boss, eval_budget, time_budget = job
    label, make_plan, spec = TEAMS[index]
    alloc = _alloc_from_spec(spec)
    members = alloc.as_members()
    scenario = replace(BASELINE, require_bursts=True, boss=boss)
    ctx = opt.FightContext(members, make_plan(members), scenario)
    seed = opt._result(alloc, ctx, opt.initial_gear(ctx), 'seed')
    start = opt.refine(alloc, seed, scenario, deep=False, fixed_weapons=True,
                       sweeps=1, max_rounds=1, energy_search=False, set_handoffs=False)

    configs = (
        # Equal evaluation budget, full refits
        ('eval_full', 'greedy', 'full', eval_budget, None),
        ('eval_full', 'score', 'full', eval_budget, None),
        ('eval_full', 'diverse', 'full', eval_budget, None),
        # Equal evaluation budget, ER shortlist (#8 measured separately)
        ('eval_er', 'diverse', 'er', eval_budget, None),
        # Equal wall-clock budget, full refits
        ('wall_full', 'greedy', 'full', None, time_budget),
        ('wall_full', 'score', 'full', None, time_budget),
        ('wall_full', 'diverse', 'full', None, time_budget),
    )

    out = []
    for group, mode, screen, mevals, tbudget in configs:
        opt._timeline.cache_clear()
        res = beam_search_rotations(
            alloc, start, scenario, 'high',
            mode=mode, beam_width=4, max_rounds=6, patience=2,
            deep=False, include_energy=True,
            rotation_screen=screen, shortlist=8,
            max_evals=mevals, time_budget_s=tbudget,
        )
        check = opt.FightContext(members, res.best.plan, scenario).ev(res.best.gear).dps(res.best.gear)
        if abs(res.best.dps - check) > 1e-6:
            raise RuntimeError(f'{label} {group} {mode} failed replay')
        out.append((label, boss or 'dummy', group, mode, screen, round(start.dps, 2),
                    round(res.best.dps, 2), res.evaluations, res.screen_evaluations,
                    res.rounds, round(res.elapsed_s, 3), res.stopped_reason))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--eval-budget', type=int, default=60)
    parser.add_argument('--time-budget', type=float, default=6.0)
    parser.add_argument('--boss', default='Guardian')
    parser.add_argument('--no-boss', action='store_true')
    parser.add_argument('--boss-only', action='store_true')
    args = parser.parse_args()

    bosses = [''] if args.no_boss else ([args.boss] if args.boss_only else ['', args.boss])
    jobs = [(i, boss, args.eval_budget, args.time_budget) for boss in bosses for i in range(len(TEAMS))]
    with ProcessPoolExecutor(max_workers=8, initializer=lower_priority) as pool:
        nested = list(pool.map(_run_team, jobs))
    rows = [r for group in nested for r in group]

    writer = csv.writer(sys.stdout)
    writer.writerow(['team', 'scenario', 'budget', 'mode', 'screen', 'seed_dps', 'best_dps',
                     'evals', 'screen_evals', 'rounds', 'elapsed_s', 'stopped'])
    writer.writerows(rows)


if __name__ == '__main__':
    main()
