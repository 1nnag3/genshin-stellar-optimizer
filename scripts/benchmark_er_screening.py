"""Benchmark rotation candidate screening (#8): full refit vs raw shortlist vs ER-priced shortlist.

Reads shipped kit data, runs the eight Generic teams from scripts/benchmark_search_moves.py on both
the 120 s zero-Energy dummy and a boss (default Guardian), and prints CSV with shortlist sizes,
lost winners, worst score loss, summed CPU seconds, and end-to-end runtime. Writes no files.

Run: python scripts/benchmark_er_screening.py --shortlists 4 8 --boss Guardian
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
from dataclasses import replace
from pathlib import Path
import sys
from time import perf_counter, process_time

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


def _alloc_from_spec(spec):
    entries = []
    for token in spec.split():
        member = token.rstrip('*')
        entries.append((member[:-1], int(member[-1]), token.endswith('*')))
    return Allocation(tuple(sorted(entries)))


def _eval_team(job):
    index, boss, shortlists = job
    label, make_plan, spec = TEAMS[index]
    alloc = _alloc_from_spec(spec)
    members = alloc.as_members()
    scenario = replace(BASELINE, require_bursts=True, boss=boss)
    ctx = opt.FightContext(members, make_plan(members), scenario)
    seed = opt._result(alloc, ctx, opt.initial_gear(ctx), 'seed')
    # Match issue #8 setup: one shallow round and one gear sweep with fixed weapons, then one rotation pass.
    r1 = opt.refine(alloc, seed, scenario, deep=False, fixed_weapons=True,
                    sweeps=1, max_rounds=1, energy_search=False, set_handoffs=False)
    gear = list(r1.gear)
    ctx_r1 = opt.FightContext(members, r1.plan, scenario)
    opt.search_gear(ctx_r1, gear, sweeps=1, fixed_weapons=True)
    start = opt._result(alloc, ctx_r1, gear, 'B')
    plans = list(opt.rotation_trials(members, start.plan, openings=True,
                                     free_beams=scenario.free_beams, honor_grid=True))

    rows = []
    policies = [('full', 0, False)]
    for k in shortlists:
        policies.append(('raw', k, False))
        policies.append(('er_noprobing', k, False))
        policies.append(('er_probe', k, True))

    full_dps = None
    for name, k, probe in policies:
        mode = 'full' if name == 'full' else 'raw' if name == 'raw' else 'er'
        opt._timeline.cache_clear()
        w0 = perf_counter()
        c0 = process_time()
        res = opt._evaluate_rotation_candidates(
            alloc, start, plans, scenario, 'high',
            rotation_screen=mode, shortlist=k or len(plans), probe_misses=probe,
        )
        cpu = process_time() - c0
        wall = perf_counter() - w0
        check = opt.FightContext(members, res.plan, scenario).ev(res.gear).dps(res.gear)
        if abs(res.dps - check) > 1e-6:
            raise RuntimeError(f'{label} {name} did not replay: {res.dps} vs {check}')
        if name == 'full':
            full_dps = res.dps
        rows.append((label, boss or 'dummy', name, k, len(plans), start.dps, full_dps, res.dps, cpu, wall))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shortlists', type=int, nargs='+', default=[4, 8])
    parser.add_argument('--boss', default='Guardian')
    parser.add_argument('--no-boss', action='store_true')
    args = parser.parse_args()

    bosses = [''] if args.no_boss else ['', args.boss]
    jobs = [(i, boss, tuple(args.shortlists)) for boss in bosses for i in range(len(TEAMS))]
    with ProcessPoolExecutor(max_workers=8, initializer=lower_priority) as pool:
        nested = list(pool.map(_eval_team, jobs))
    all_rows = [row for group in nested for row in group]

    out = csv.writer(sys.stdout)
    out.writerow(['scenario', 'policy', 'shortlist', 'proposals', 'matched', 'lost_winners',
                  'worst_loss_pct', 'cpu_s', 'wall_s'])
    by_key = {}
    for row in all_rows:
        _, scen, policy, k, n_prop, start_dps, full_dps, dps, cpu, wall = row
        by_key.setdefault((scen, policy, k), []).append((n_prop, full_dps, dps, cpu, wall))
    for (scen, policy, k), items in by_key.items():
        total_prop = sum(x[0] for x in items)
        matched = sum(1 for _, full_d, d, _, _ in items if d >= full_d - 1e-6)
        lost = len(items) - matched
        worst_loss = max(((full_d - d) / full_d * 100. if full_d > 0 else 0.) for _, full_d, d, _, _ in items)
        cpu_s = sum(x[3] for x in items)
        wall_s = sum(x[4] for x in items)
        out.writerow([scen, policy, k, total_prop, f'{matched}/{len(items)}', lost,
                      round(worst_loss, 4), round(cpu_s, 3), round(wall_s, 3)])


if __name__ == '__main__':
    main()
